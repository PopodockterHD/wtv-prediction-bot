import os
import sqlite3
import asyncio
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

# ============================================================
# WTV Prediction Bot V2
# ============================================================
# Features:
# - Eigene WTV-Fahrerliste
# - Fahrer-Autocomplete
# - Pole + P1/P2/P3 Prediction
# - Deadline in Europe/Vienna
# - Automatische Punkte
# - Gesamtwertung
# - Rundenhistorie
# - Management über eigene Discord-Rolle
# - SQLite Speicherung
# ============================================================

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")
MANAGER_ROLE_NAME = os.getenv("PREDICTION_ROLE_NAME", "Predictionleitung")
DB_PATH = os.getenv("DB_PATH", "predictions.db")

VIENNA = ZoneInfo("Europe/Vienna")
EMBED_COLOR = 0xE10600

# -------------------------
# Punktesystem
# -------------------------
POINTS_POLE_EXACT = 5
POINTS_P1_EXACT = 10
POINTS_P2_EXACT = 8
POINTS_P3_EXACT = 6
POINTS_PODIUM_WRONG_POSITION = 2

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree
db_lock = asyncio.Lock()


# ============================================================
# Datenbank
# ============================================================

def get_db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with get_db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS drivers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                team TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                created_at_utc TEXT NOT NULL
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS rounds (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                grand_prix TEXT NOT NULL,
                deadline_utc TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                pole_result TEXT,
                p1_result TEXT,
                p2_result TEXT,
                p3_result TEXT,
                created_by INTEGER NOT NULL,
                created_at_utc TEXT NOT NULL,
                scored_at_utc TEXT
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS predictions (
                round_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                user_name TEXT NOT NULL,
                pole TEXT NOT NULL,
                p1 TEXT NOT NULL,
                p2 TEXT NOT NULL,
                p3 TEXT NOT NULL,
                submitted_at_utc TEXT NOT NULL,
                points INTEGER,
                PRIMARY KEY (round_id, user_id),
                FOREIGN KEY (round_id) REFERENCES rounds(id)
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS score_adjustments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                user_name TEXT NOT NULL,
                points INTEGER NOT NULL,
                reason TEXT,
                created_by INTEGER NOT NULL,
                created_at_utc TEXT NOT NULL
            )
        """)

        con.commit()


def utc_now_iso():
    return datetime.now(timezone.utc).isoformat()


def clean_text(value: str) -> str:
    return " ".join(value.strip().split())


def normalize(value: str) -> str:
    return clean_text(value).casefold()


def parse_vienna_deadline(value: str) -> datetime:
    dt = datetime.strptime(value.strip(), "%d.%m.%Y %H:%M")
    return dt.replace(tzinfo=VIENNA)


def discord_time(iso_utc: str) -> str:
    dt = datetime.fromisoformat(iso_utc).astimezone(timezone.utc)
    unix = int(dt.timestamp())
    return f"<t:{unix}:F>\n<t:{unix}:R>"


def status_label(status: str) -> str:
    return {
        "OPEN": "🟢 Offen",
        "CLOSED": "🔒 Geschlossen",
        "SCORED": "✅ Ausgewertet",
    }.get(status, status)


def scoring_text() -> str:
    return (
        f"🎯 Pole exakt: **{POINTS_POLE_EXACT} P**\n"
        f"🥇 P1 exakt: **{POINTS_P1_EXACT} P**\n"
        f"🥈 P2 exakt: **{POINTS_P2_EXACT} P**\n"
        f"🥉 P3 exakt: **{POINTS_P3_EXACT} P**\n"
        f"↔️ Podiumsfahrer richtig, falsche Position: **{POINTS_PODIUM_WRONG_POSITION} P**"
    )


def make_embed(title: str, description: Optional[str] = None):
    return discord.Embed(
        title=title,
        description=description,
        color=EMBED_COLOR
    )


def round_is_expired(row: sqlite3.Row) -> bool:
    deadline = datetime.fromisoformat(row["deadline_utc"]).astimezone(timezone.utc)
    return datetime.now(timezone.utc) >= deadline


async def auto_close_round(row):
    if row and row["status"] == "OPEN" and round_is_expired(row):
        async with db_lock:
            with get_db() as con:
                con.execute("UPDATE rounds SET status='CLOSED' WHERE id=?", (row["id"],))
                con.commit()
                row = con.execute("SELECT * FROM rounds WHERE id=?", (row["id"],)).fetchone()
    return row


async def latest_unfinished_round():
    async with db_lock:
        with get_db() as con:
            row = con.execute("""
                SELECT * FROM rounds
                WHERE status IN ('OPEN', 'CLOSED')
                ORDER BY id DESC
                LIMIT 1
            """).fetchone()

    if row:
        row = await auto_close_round(row)
    return row


async def latest_round():
    async with db_lock:
        with get_db() as con:
            row = con.execute("""
                SELECT * FROM rounds
                ORDER BY id DESC
                LIMIT 1
            """).fetchone()

    if row:
        row = await auto_close_round(row)
    return row


# ============================================================
# Rechte
# ============================================================

def is_manager(member: discord.Member) -> bool:
    if member.guild_permissions.administrator:
        return True
    return any(role.name == MANAGER_ROLE_NAME for role in member.roles)


async def require_manager(interaction: discord.Interaction) -> bool:
    if not isinstance(interaction.user, discord.Member) or not is_manager(interaction.user):
        if interaction.response.is_done():
            await interaction.followup.send(
                f"❌ Dafür brauchst du die Rolle **{MANAGER_ROLE_NAME}** oder Administrator-Rechte.",
                ephemeral=True
            )
        else:
            await interaction.response.send_message(
                f"❌ Dafür brauchst du die Rolle **{MANAGER_ROLE_NAME}** oder Administrator-Rechte.",
                ephemeral=True
            )
        return False
    return True


# ============================================================
# Fahrer / Autocomplete
# ============================================================

async def active_driver_names() -> list[str]:
    async with db_lock:
        with get_db() as con:
            rows = con.execute("""
                SELECT name FROM drivers
                WHERE active=1
                ORDER BY name COLLATE NOCASE ASC
            """).fetchall()
    return [r["name"] for r in rows]


async def driver_autocomplete(
    interaction: discord.Interaction,
    current: str
) -> list[app_commands.Choice[str]]:
    drivers = await active_driver_names()
    query = current.casefold().strip()

    if query:
        matches = [d for d in drivers if query in d.casefold()]
    else:
        matches = drivers

    return [
        app_commands.Choice(name=d[:100], value=d[:100])
        for d in matches[:25]
    ]


async def validate_driver_names(values: list[str]) -> tuple[bool, Optional[str]]:
    available = await active_driver_names()
    lookup = {normalize(d): d for d in available}

    for value in values:
        if normalize(value) not in lookup:
            return False, value

    return True, None


# ============================================================
# Punkte
# ============================================================

def calculate_points(pred: sqlite3.Row, result: sqlite3.Row) -> int:
    points = 0

    if normalize(pred["pole"]) == normalize(result["pole_result"]):
        points += POINTS_POLE_EXACT

    predicted = [pred["p1"], pred["p2"], pred["p3"]]
    actual = [result["p1_result"], result["p2_result"], result["p3_result"]]
    exact_points = [POINTS_P1_EXACT, POINTS_P2_EXACT, POINTS_P3_EXACT]
    actual_norm = [normalize(x) for x in actual]

    for idx, driver in enumerate(predicted):
        norm = normalize(driver)
        if norm == actual_norm[idx]:
            points += exact_points[idx]
        elif norm in actual_norm:
            points += POINTS_PODIUM_WRONG_POSITION

    return points


# ============================================================
# Bot Events
# ============================================================

@bot.event
async def setup_hook():
    init_db()

    if GUILD_ID:
        guild = discord.Object(id=int(GUILD_ID))
        tree.copy_global_to(guild=guild)
        synced = await tree.sync(guild=guild)
        print(f"✅ {len(synced)} Commands auf Test-Guild {GUILD_ID} synchronisiert.")
    else:
        synced = await tree.sync()
        print(f"✅ {len(synced)} globale Commands synchronisiert.")


@bot.event
async def on_ready():
    print(f"🏁 WTV Prediction Bot V2 online als {bot.user} ({bot.user.id})")


# ============================================================
# PUBLIC COMMANDS
# ============================================================

@tree.command(name="predictionhelp", description="Zeigt alle Commands des WTV Prediction Bots.")
async def predictionhelp(interaction: discord.Interaction):
    embed = make_embed("🏁 WTV Prediction Bot — Hilfe")

    embed.add_field(
        name="👥 Öffentlich",
        value=(
            "`/predictioninfo` — aktuelle Runde\n"
            "`/predict` — Tipp abgeben oder ändern\n"
            "`/myprediction` — eigenen Tipp ansehen\n"
            "`/predictionstandings` — Gesamtwertung\n"
            "`/predictionhistory` — bisherige Rennen\n"
            "`/predictiondrivers` — Fahrerliste"
        ),
        inline=False
    )

    embed.add_field(
        name=f"🛠️ {MANAGER_ROLE_NAME} / Admin",
        value=(
            "`/newprediction` — neue Runde\n"
            "`/closeprediction` — Runde schließen\n"
            "`/setpredictionresult` — Ergebnis & Auswertung\n"
            "`/allpredictions` — alle Tipps ansehen\n"
            "`/addpredictiondriver` — Fahrer hinzufügen\n"
            "`/editpredictiondriver` — Fahrer bearbeiten\n"
            "`/removepredictiondriver` — Fahrer deaktivieren\n"
            "`/deletepredictionround` — aktuelle Runde löschen"
        ),
        inline=False
    )

    embed.add_field(name="📊 Punktesystem", value=scoring_text(), inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@tree.command(name="predictiondrivers", description="Zeigt alle aktiven Fahrer für Predictions.")
async def predictiondrivers(interaction: discord.Interaction):
    async with db_lock:
        with get_db() as con:
            rows = con.execute("""
                SELECT name, team
                FROM drivers
                WHERE active=1
                ORDER BY COALESCE(team, ''), name COLLATE NOCASE
            """).fetchall()

    if not rows:
        await interaction.response.send_message(
            "ℹ️ Es sind noch keine Fahrer eingetragen. Die Predictionleitung kann `/addpredictiondriver` verwenden.",
            ephemeral=True
        )
        return

    lines = []
    for row in rows:
        if row["team"]:
            lines.append(f"**{row['name']}** — {row['team']}")
        else:
            lines.append(f"**{row['name']}**")

    # Discord description limit vorsichtig einhalten
    chunks = []
    current = ""
    for line in lines:
        candidate = current + ("\n" if current else "") + line
        if len(candidate) > 3800:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)

    embed = make_embed("👥 WTV Prediction — Fahrerliste", chunks[0])
    if len(chunks) > 1:
        embed.set_footer(text=f"{len(rows)} aktive Fahrer — Anzeige gekürzt.")
    else:
        embed.set_footer(text=f"{len(rows)} aktive Fahrer")
    await interaction.response.send_message(embed=embed)


@tree.command(name="predictioninfo", description="Zeigt die aktuelle Prediction-Runde.")
async def predictioninfo(interaction: discord.Interaction):
    row = await latest_unfinished_round()
    if not row:
        row = await latest_round()

    if not row:
        await interaction.response.send_message("ℹ️ Es gibt noch keine Prediction-Runde.", ephemeral=True)
        return

    embed = make_embed(f"🏎️ WTV Prediction — {row['grand_prix']}")
    embed.add_field(name="Status", value=status_label(row["status"]), inline=True)
    embed.add_field(name="Deadline", value=discord_time(row["deadline_utc"]), inline=False)
    embed.add_field(name="Punktesystem", value=scoring_text(), inline=False)

    async with db_lock:
        with get_db() as con:
            count = con.execute(
                "SELECT COUNT(*) AS c FROM predictions WHERE round_id=?",
                (row["id"],)
            ).fetchone()["c"]

    embed.add_field(name="Abgegebene Tipps", value=str(count), inline=True)

    if row["status"] == "OPEN":
        embed.set_footer(text="Tipp abgeben oder ändern: /predict")
    elif row["status"] == "CLOSED":
        embed.set_footer(text="Tipps sind geschlossen. Ergebnis steht noch aus.")
    else:
        embed.add_field(
            name="🏁 Ergebnis",
            value=(
                f"🎯 Pole: **{row['pole_result']}**\n"
                f"🥇 **{row['p1_result']}**\n"
                f"🥈 **{row['p2_result']}**\n"
                f"🥉 **{row['p3_result']}**"
            ),
            inline=False
        )

    await interaction.response.send_message(embed=embed)


@tree.command(name="predict", description="Gib deinen Tipp für die aktuelle Runde ab oder ändere ihn.")
@app_commands.describe(
    pole="Pole-Sitter",
    p1="Rennsieger",
    p2="Zweiter Platz",
    p3="Dritter Platz"
)
@app_commands.autocomplete(
    pole=driver_autocomplete,
    p1=driver_autocomplete,
    p2=driver_autocomplete,
    p3=driver_autocomplete
)
async def predict(interaction: discord.Interaction, pole: str, p1: str, p2: str, p3: str):
    row = await latest_unfinished_round()

    if not row or row["status"] != "OPEN":
        await interaction.response.send_message("❌ Aktuell ist keine Prediction-Runde offen.", ephemeral=True)
        return

    values = [clean_text(pole), clean_text(p1), clean_text(p2), clean_text(p3)]

    valid, bad_value = await validate_driver_names(values)
    if not valid:
        await interaction.response.send_message(
            f"❌ **{bad_value}** ist nicht in der aktiven WTV-Fahrerliste. Bitte einen Fahrer aus dem Autocomplete auswählen.",
            ephemeral=True
        )
        return

    podium = values[1:]
    if len({normalize(x) for x in podium}) != 3:
        await interaction.response.send_message(
            "❌ P1, P2 und P3 müssen drei unterschiedliche Fahrer sein.",
            ephemeral=True
        )
        return

    async with db_lock:
        with get_db() as con:
            con.execute("""
                INSERT INTO predictions
                    (round_id, user_id, user_name, pole, p1, p2, p3, submitted_at_utc, points)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT(round_id, user_id) DO UPDATE SET
                    user_name=excluded.user_name,
                    pole=excluded.pole,
                    p1=excluded.p1,
                    p2=excluded.p2,
                    p3=excluded.p3,
                    submitted_at_utc=excluded.submitted_at_utc,
                    points=NULL
            """, (
                row["id"],
                interaction.user.id,
                interaction.user.display_name,
                *values,
                utc_now_iso()
            ))
            con.commit()

    embed = make_embed("✅ Prediction gespeichert")
    embed.add_field(name="Grand Prix", value=f"**{row['grand_prix']}**", inline=False)
    embed.add_field(name="🎯 Pole", value=values[0], inline=False)
    embed.add_field(name="🥇 P1", value=values[1], inline=True)
    embed.add_field(name="🥈 P2", value=values[2], inline=True)
    embed.add_field(name="🥉 P3", value=values[3], inline=True)
    embed.add_field(name="Deadline", value=discord_time(row["deadline_utc"]), inline=False)
    embed.set_footer(text="Bis zur Deadline kannst du /predict erneut verwenden und deinen Tipp ändern.")

    await interaction.response.send_message(embed=embed, ephemeral=True)


@tree.command(name="myprediction", description="Zeigt deinen Tipp für die aktuelle oder letzte Runde.")
async def myprediction(interaction: discord.Interaction):
    row = await latest_unfinished_round()
    if not row:
        row = await latest_round()

    if not row:
        await interaction.response.send_message("ℹ️ Es gibt noch keine Prediction-Runde.", ephemeral=True)
        return

    async with db_lock:
        with get_db() as con:
            pred = con.execute("""
                SELECT * FROM predictions
                WHERE round_id=? AND user_id=?
            """, (row["id"], interaction.user.id)).fetchone()

    if not pred:
        await interaction.response.send_message(
            f"ℹ️ Du hast für **{row['grand_prix']}** keinen Tipp abgegeben.",
            ephemeral=True
        )
        return

    embed = make_embed(f"🔮 Dein Tipp — {row['grand_prix']}")
    embed.add_field(name="🎯 Pole", value=pred["pole"], inline=False)
    embed.add_field(name="🥇 P1", value=pred["p1"], inline=True)
    embed.add_field(name="🥈 P2", value=pred["p2"], inline=True)
    embed.add_field(name="🥉 P3", value=pred["p3"], inline=True)

    if pred["points"] is not None:
        embed.add_field(name="🏆 Punkte", value=f"**{pred['points']} P**", inline=False)
    else:
        embed.add_field(name="Status", value=status_label(row["status"]), inline=False)

    await interaction.response.send_message(embed=embed, ephemeral=True)


@tree.command(name="predictionstandings", description="Zeigt die Gesamtwertung der WTV Prediction-WM.")
async def predictionstandings(interaction: discord.Interaction):
    async with db_lock:
        with get_db() as con:
            rows = con.execute("""
                WITH base AS (
                    SELECT
                        user_id,
                        MAX(user_name) AS user_name,
                        COALESCE(SUM(points), 0) AS prediction_points,
                        COUNT(CASE WHEN points IS NOT NULL THEN 1 END) AS scored_rounds
                    FROM predictions
                    GROUP BY user_id
                ),
                adj AS (
                    SELECT
                        user_id,
                        MAX(user_name) AS user_name,
                        COALESCE(SUM(points), 0) AS adjustment_points
                    FROM score_adjustments
                    GROUP BY user_id
                ),
                combined AS (
                    SELECT
                        b.user_id AS user_id,
                        b.user_name AS user_name,
                        b.prediction_points + COALESCE(a.adjustment_points, 0) AS total_points,
                        b.scored_rounds AS scored_rounds
                    FROM base b
                    LEFT JOIN adj a ON a.user_id=b.user_id

                    UNION ALL

                    SELECT
                        a.user_id AS user_id,
                        a.user_name AS user_name,
                        a.adjustment_points AS total_points,
                        0 AS scored_rounds
                    FROM adj a
                    WHERE NOT EXISTS (
                        SELECT 1 FROM base b WHERE b.user_id=a.user_id
                    )
                )
                SELECT *
                FROM combined
                ORDER BY total_points DESC, user_name COLLATE NOCASE ASC
                LIMIT 25
            """).fetchall()

    if not rows:
        await interaction.response.send_message("ℹ️ Es gibt noch keine Prediction-Wertung.", ephemeral=True)
        return

    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for i, row in enumerate(rows, start=1):
        rank = medals[i - 1] if i <= 3 else f"`{i}.`"
        lines.append(
            f"{rank} **{row['user_name']}** — **{row['total_points']} P** "
            f"· {row['scored_rounds']} Rennen"
        )

    embed = make_embed("🏆 WTV Prediction Championship", "\n".join(lines))
    embed.set_footer(text="Gesamtpunkte aus allen ausgewerteten Prediction-Runden.")
    await interaction.response.send_message(embed=embed)


@tree.command(name="predictionhistory", description="Zeigt die zuletzt ausgewerteten Prediction-Rennen.")
async def predictionhistory(interaction: discord.Interaction):
    async with db_lock:
        with get_db() as con:
            rows = con.execute("""
                SELECT
                    r.id,
                    r.grand_prix,
                    r.pole_result,
                    r.p1_result,
                    r.p2_result,
                    r.p3_result,
                    (
                        SELECT MAX(p.points)
                        FROM predictions p
                        WHERE p.round_id=r.id
                    ) AS best_points
                FROM rounds r
                WHERE r.status='SCORED'
                ORDER BY r.id DESC
                LIMIT 10
            """).fetchall()

    if not rows:
        await interaction.response.send_message("ℹ️ Es wurden noch keine Runden ausgewertet.", ephemeral=True)
        return

    lines = []
    for row in rows:
        best = row["best_points"] if row["best_points"] is not None else 0
        lines.append(
            f"**{row['grand_prix']}** — Sieger: **{row['p1_result']}** · Beste Prediction: **{best} P**"
        )

    embed = make_embed("📚 WTV Prediction — Historie", "\n".join(lines))
    await interaction.response.send_message(embed=embed)


# ============================================================
# MANAGEMENT: DRIVER LIST
# ============================================================

@tree.command(name="addpredictiondriver", description="Fügt einen Fahrer zur Prediction-Fahrerliste hinzu.")
@app_commands.describe(name="Fahrername", team="Optional: Teamname")
async def addpredictiondriver(interaction: discord.Interaction, name: str, team: Optional[str] = None):
    if not await require_manager(interaction):
        return

    name = clean_text(name)
    team = clean_text(team) if team else None

    if len(name) < 2 or len(name) > 100:
        await interaction.response.send_message("❌ Ungültiger Fahrername.", ephemeral=True)
        return

    async with db_lock:
        with get_db() as con:
            existing = con.execute(
                "SELECT * FROM drivers WHERE name=? COLLATE NOCASE",
                (name,)
            ).fetchone()

            if existing:
                con.execute(
                    "UPDATE drivers SET active=1, team=? WHERE id=?",
                    (team, existing["id"])
                )
            else:
                con.execute("""
                    INSERT INTO drivers (name, team, active, created_at_utc)
                    VALUES (?, ?, 1, ?)
                """, (name, team, utc_now_iso()))
            con.commit()

    suffix = f" — **{team}**" if team else ""
    await interaction.response.send_message(
        f"✅ **{name}**{suffix} ist jetzt in der Prediction-Fahrerliste.",
        ephemeral=True
    )


async def driver_edit_autocomplete(interaction: discord.Interaction, current: str):
    return await driver_autocomplete(interaction, current)


@tree.command(name="editpredictiondriver", description="Ändert Name oder Team eines Prediction-Fahrers.")
@app_commands.describe(
    fahrer="Aktueller Fahrer",
    neuer_name="Optional: neuer Fahrername",
    neues_team="Optional: neues Team"
)
@app_commands.autocomplete(fahrer=driver_edit_autocomplete)
async def editpredictiondriver(
    interaction: discord.Interaction,
    fahrer: str,
    neuer_name: Optional[str] = None,
    neues_team: Optional[str] = None
):
    if not await require_manager(interaction):
        return

    async with db_lock:
        with get_db() as con:
            row = con.execute(
                "SELECT * FROM drivers WHERE name=? COLLATE NOCASE AND active=1",
                (clean_text(fahrer),)
            ).fetchone()

            if not row:
                await interaction.response.send_message("❌ Fahrer nicht gefunden.", ephemeral=True)
                return

            final_name = clean_text(neuer_name) if neuer_name else row["name"]
            final_team = clean_text(neues_team) if neues_team is not None else row["team"]

            try:
                con.execute(
                    "UPDATE drivers SET name=?, team=? WHERE id=?",
                    (final_name, final_team, row["id"])
                )
                con.commit()
            except sqlite3.IntegrityError:
                await interaction.response.send_message(
                    "❌ Ein Fahrer mit diesem Namen existiert bereits.",
                    ephemeral=True
                )
                return

    await interaction.response.send_message(
        f"✅ Fahrer aktualisiert: **{final_name}**"
        + (f" — **{final_team}**" if final_team else ""),
        ephemeral=True
    )


@tree.command(name="removepredictiondriver", description="Deaktiviert einen Fahrer für zukünftige Predictions.")
@app_commands.describe(fahrer="Fahrer, der deaktiviert werden soll")
@app_commands.autocomplete(fahrer=driver_edit_autocomplete)
async def removepredictiondriver(interaction: discord.Interaction, fahrer: str):
    if not await require_manager(interaction):
        return

    async with db_lock:
        with get_db() as con:
            row = con.execute(
                "SELECT * FROM drivers WHERE name=? COLLATE NOCASE AND active=1",
                (clean_text(fahrer),)
            ).fetchone()

            if not row:
                await interaction.response.send_message("❌ Fahrer nicht gefunden.", ephemeral=True)
                return

            con.execute("UPDATE drivers SET active=0 WHERE id=?", (row["id"],))
            con.commit()

    await interaction.response.send_message(
        f"🗑️ **{row['name']}** wurde für zukünftige Predictions deaktiviert.\n"
        "Alte Predictions und Ergebnisse bleiben erhalten.",
        ephemeral=True
    )


# ============================================================
# MANAGEMENT: ROUNDS
# ============================================================

@tree.command(name="newprediction", description="Erstellt eine neue WTV Prediction-Runde.")
@app_commands.describe(
    grand_prix="z. B. Niederlande GP",
    deadline="Österreichische Zeit: TT.MM.JJJJ HH:MM"
)
async def newprediction(interaction: discord.Interaction, grand_prix: str, deadline: str):
    if not await require_manager(interaction):
        return

    drivers = await active_driver_names()
    if len(drivers) < 3:
        await interaction.response.send_message(
            "❌ Vor einer Prediction müssen mindestens **3 aktive Fahrer** mit `/addpredictiondriver` eingetragen sein.",
            ephemeral=True
        )
        return

    try:
        deadline_local = parse_vienna_deadline(deadline)
    except ValueError:
        await interaction.response.send_message(
            "❌ Falsches Format. Beispiel: `06.09.2026 14:55`",
            ephemeral=True
        )
        return

    if deadline_local <= datetime.now(VIENNA):
        await interaction.response.send_message("❌ Die Deadline muss in der Zukunft liegen.", ephemeral=True)
        return

    existing = await latest_unfinished_round()
    if existing:
        await interaction.response.send_message(
            f"❌ **{existing['grand_prix']}** ist noch nicht ausgewertet.",
            ephemeral=True
        )
        return

    gp = clean_text(grand_prix)
    deadline_utc = deadline_local.astimezone(timezone.utc).isoformat()

    async with db_lock:
        with get_db() as con:
            cur = con.execute("""
                INSERT INTO rounds
                    (grand_prix, deadline_utc, status, created_by, created_at_utc)
                VALUES (?, ?, 'OPEN', ?, ?)
            """, (
                gp,
                deadline_utc,
                interaction.user.id,
                utc_now_iso()
            ))
            round_id = cur.lastrowid
            con.commit()

    embed = make_embed(f"🏁 Neue Prediction — {gp}")
    embed.add_field(name="Deadline", value=discord_time(deadline_utc), inline=False)
    embed.add_field(
        name="Was wird getippt?",
        value="🎯 Pole Position\n🥇 P1\n🥈 P2\n🥉 P3",
        inline=True
    )
    embed.add_field(name="Punkte", value=scoring_text(), inline=False)
    embed.add_field(name="Prediction-ID", value=f"`{round_id}`", inline=True)
    embed.set_footer(text="Tipp abgeben: /predict")

    await interaction.response.send_message(embed=embed)


@tree.command(name="closeprediction", description="Schließt die aktuell offene Runde sofort.")
async def closeprediction(interaction: discord.Interaction):
    if not await require_manager(interaction):
        return

    row = await latest_unfinished_round()
    if not row or row["status"] != "OPEN":
        await interaction.response.send_message("❌ Es gibt keine offene Prediction-Runde.", ephemeral=True)
        return

    async with db_lock:
        with get_db() as con:
            con.execute("UPDATE rounds SET status='CLOSED' WHERE id=?", (row["id"],))
            con.commit()

    await interaction.response.send_message(
        f"🔒 **{row['grand_prix']}** wurde geschlossen. Es können keine Tipps mehr geändert werden."
    )


@tree.command(name="setpredictionresult", description="Trägt das Ergebnis ein und wertet alle Predictions aus.")
@app_commands.describe(
    pole="Offizieller Pole-Sitter",
    p1="Rennsieger",
    p2="Zweiter Platz",
    p3="Dritter Platz"
)
@app_commands.autocomplete(
    pole=driver_autocomplete,
    p1=driver_autocomplete,
    p2=driver_autocomplete,
    p3=driver_autocomplete
)
async def setpredictionresult(
    interaction: discord.Interaction,
    pole: str,
    p1: str,
    p2: str,
    p3: str
):
    if not await require_manager(interaction):
        return

    row = await latest_unfinished_round()
    if not row:
        await interaction.response.send_message("❌ Es gibt keine Runde zum Auswerten.", ephemeral=True)
        return

    values = [clean_text(pole), clean_text(p1), clean_text(p2), clean_text(p3)]

    valid, bad_value = await validate_driver_names(values)
    if not valid:
        await interaction.response.send_message(
            f"❌ **{bad_value}** ist nicht in der aktiven Fahrerliste.",
            ephemeral=True
        )
        return

    if len({normalize(x) for x in values[1:]}) != 3:
        await interaction.response.send_message(
            "❌ P1, P2 und P3 müssen drei unterschiedliche Fahrer sein.",
            ephemeral=True
        )
        return

    await interaction.response.defer()

    async with db_lock:
        with get_db() as con:
            con.execute("""
                UPDATE rounds
                SET
                    status='CLOSED',
                    pole_result=?,
                    p1_result=?,
                    p2_result=?,
                    p3_result=?
                WHERE id=?
            """, (*values, row["id"]))

            result = con.execute(
                "SELECT * FROM rounds WHERE id=?",
                (row["id"],)
            ).fetchone()

            predictions = con.execute(
                "SELECT * FROM predictions WHERE round_id=?",
                (row["id"],)
            ).fetchall()

            results = []

            for pred in predictions:
                pts = calculate_points(pred, result)
                con.execute("""
                    UPDATE predictions
                    SET points=?
                    WHERE round_id=? AND user_id=?
                """, (pts, row["id"], pred["user_id"]))
                results.append((pred["user_name"], pts))

            con.execute("""
                UPDATE rounds
                SET status='SCORED', scored_at_utc=?
                WHERE id=?
            """, (utc_now_iso(), row["id"]))

            con.commit()

    results.sort(key=lambda x: (-x[1], x[0].casefold()))

    embed = make_embed(f"🏆 Prediction ausgewertet — {row['grand_prix']}")
    embed.add_field(
        name="Offizielles Ergebnis",
        value=(
            f"🎯 Pole: **{values[0]}**\n"
            f"🥇 **{values[1]}**\n"
            f"🥈 **{values[2]}**\n"
            f"🥉 **{values[3]}**"
        ),
        inline=False
    )

    if results:
        ranking = []
        medals = ["🥇", "🥈", "🥉"]
        for idx, (name, pts) in enumerate(results[:10], start=1):
            prefix = medals[idx - 1] if idx <= 3 else f"`{idx}.`"
            ranking.append(f"{prefix} **{name}** — **{pts} P**")
        embed.add_field(name="Rundenwertung", value="\n".join(ranking), inline=False)
    else:
        embed.add_field(name="Rundenwertung", value="Keine Tipps abgegeben.", inline=False)

    embed.set_footer(text="Gesamtwertung: /predictionstandings")
    await interaction.followup.send(embed=embed)


@tree.command(name="allpredictions", description="Zeigt alle Tipps der aktuellen Runde.")
async def allpredictions(interaction: discord.Interaction):
    if not await require_manager(interaction):
        return

    row = await latest_unfinished_round()
    if not row:
        row = await latest_round()

    if not row:
        await interaction.response.send_message("❌ Keine Prediction-Runde vorhanden.", ephemeral=True)
        return

    async with db_lock:
        with get_db() as con:
            preds = con.execute("""
                SELECT *
                FROM predictions
                WHERE round_id=?
                ORDER BY user_name COLLATE NOCASE
            """, (row["id"],)).fetchall()

    if not preds:
        await interaction.response.send_message("ℹ️ Noch keine Tipps abgegeben.", ephemeral=True)
        return

    lines = []
    for pred in preds:
        line = (
            f"**{pred['user_name']}** — "
            f"Pole: `{pred['pole']}` · "
            f"P1: `{pred['p1']}` · "
            f"P2: `{pred['p2']}` · "
            f"P3: `{pred['p3']}`"
        )
        if pred["points"] is not None:
            line += f" · **{pred['points']} P**"
        lines.append(line)

    # sichere Kürzung bei sehr vielen Teilnehmern
    text = ""
    shown = 0
    for line in lines:
        candidate = text + ("\n\n" if text else "") + line
        if len(candidate) > 3900:
            break
        text = candidate
        shown += 1

    embed = make_embed(f"📋 Predictions — {row['grand_prix']}", text)
    if shown < len(lines):
        embed.set_footer(text=f"{shown}/{len(lines)} Tipps angezeigt.")
    else:
        embed.set_footer(text=f"{len(lines)} Tipps")
    await interaction.response.send_message(embed=embed, ephemeral=True)


@tree.command(name="deletepredictionround", description="Löscht die aktuelle nicht ausgewertete Runde samt Tipps.")
async def deletepredictionround(interaction: discord.Interaction):
    if not await require_manager(interaction):
        return

    row = await latest_unfinished_round()
    if not row:
        await interaction.response.send_message(
            "❌ Es gibt keine offene/geschlossene Runde zum Löschen.",
            ephemeral=True
        )
        return

    async with db_lock:
        with get_db() as con:
            con.execute("DELETE FROM predictions WHERE round_id=?", (row["id"],))
            con.execute("DELETE FROM rounds WHERE id=?", (row["id"],))
            con.commit()

    await interaction.response.send_message(
        f"🗑️ **{row['grand_prix']}** und alle dazugehörigen Tipps wurden gelöscht.",
        ephemeral=True
    )


# ============================================================
# Fehlerbehandlung
# ============================================================

@tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError
):
    print(f"AppCommandError: {error!r}")
    msg = "❌ Beim Ausführen des Commands ist ein Fehler aufgetreten."

    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError(
            "DISCORD_TOKEN fehlt. Setze ihn lokal oder unter Railway -> Variables."
        )

    bot.run(TOKEN)
