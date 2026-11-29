"""Game rules an admin can change while the server runs (vanilla `/gamerule`, no Apply, no restart).

Only rules listed here can be set, with the kind and range each one takes, so a form can never send
a command the server would reject or that does something else."""
import re
from typing import Optional

# key, label, kind, default, (min, max) for numbers, help, group
RULES = [
    ("playersSleepingPercentage", "Players needed to skip the night", "int", 100, (0, 100),
     "Percent of players who must be asleep. 1 means one sleeper is enough.", "Daily life"),
    ("keepInventory", "Keep inventory on death", "bool", False, None, "Items and experience stay with the player.", "Daily life"),
    ("doImmediateRespawn", "Respawn straight away", "bool", False, None, "No death screen wait.", "Daily life"),
    ("naturalRegeneration", "Heal naturally", "bool", True, None, "Health comes back when fed.", "Daily life"),
    ("showDeathMessages", "Show death messages", "bool", True, None, "Tell everyone how a player died.", "Daily life"),
    ("announceAdvancements", "Announce advancements", "bool", True, None, "Tell everyone when a player earns one.", "Daily life"),
    ("doDaylightCycle", "Day and night cycle", "bool", True, None, "Off freezes the time of day.", "World"),
    ("doWeatherCycle", "Weather changes", "bool", True, None, "Off keeps the current weather.", "World"),
    ("doFireTick", "Fire spreads", "bool", True, None, "Off stops fire spreading and burning out.", "World"),
    ("mobGriefing", "Mobs can change blocks", "bool", True, None, "Off stops creepers and endermen breaking things.", "World"),
    ("randomTickSpeed", "Random tick speed", "int", 3, (0, 1000), "How fast crops and leaves grow. 3 is normal.", "World"),
    ("doMobSpawning", "Mobs spawn", "bool", True, None, "Off stops all natural spawning.", "Mobs"),
    ("doInsomnia", "Phantoms appear", "bool", True, None, "Off stops phantoms for players who do not sleep.", "Mobs"),
    ("doPatrolSpawning", "Pillager patrols", "bool", True, None, "Off stops raid patrols.", "Mobs"),
    ("doTraderSpawning", "Wandering traders", "bool", True, None, "Off stops wandering traders.", "Mobs"),
]
BY_KEY = {r[0]: r for r in RULES}
# 1.13 and later: "Gamerule x is currently set to: true" / "is now set to: true". 1.12 and older: "x = true" / "has been updated to true".
_READ = re.compile(r"(?:currently set to:|^\s*\w+\s*=)\s*(\S+)", re.I | re.M)
_SET = re.compile(r"now set to:|has been updated to", re.I)


class RuleError(ValueError):
    pass


def describe(row: tuple, value) -> dict:
    key, label, kind, default, span, help_, group = row
    out = {"key": key, "label": label, "kind": kind, "default": default, "help": help_, "group": group, "value": value}
    if span:
        out["min"], out["max"] = span
    return out


def _parse(kind: str, text: str):
    if kind == "bool":
        return True if text.lower() == "true" else False if text.lower() == "false" else None
    return int(text) if re.fullmatch(r"-?\d+", text) else None


def read_value(row: tuple, reply: Optional[str]):
    """The rule's value from the server's answer, or None when it did not answer or does not know the rule
    (older and newer Minecraft versions have different rules)."""
    m = _READ.search(reply or "")
    return _parse(row[2], m.group(1)) if m else None


def command_for(key: str, value) -> str:
    row = BY_KEY.get(key)
    if row is None:
        raise RuleError("That game rule is not one Mudhut changes")
    kind, span = row[2], row[4]
    if kind == "bool":
        if not isinstance(value, bool):
            raise RuleError(f"{row[1]} is on or off")
        return f"gamerule {key} {'true' if value else 'false'}"
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuleError(f"{row[1]} needs a whole number")
    if not span[0] <= value <= span[1]:
        raise RuleError(f"{row[1]} must be between {span[0]} and {span[1]}")
    return f"gamerule {key} {value}"


def confirmed(reply: Optional[str]) -> bool:
    return bool(_SET.search(reply or ""))
