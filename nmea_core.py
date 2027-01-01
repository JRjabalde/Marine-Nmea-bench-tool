"""NMEA 0183 bench-test sentences and passive inspection (no I/O)."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import math
import re

SENTENCES = ("GGA", "RMC", "GLL", "VTG", "ZDA")
SCENARIOS = ("Simulated position", "No fix", "Signal interruption")

@dataclass(frozen=True)
class TestData:
    lat: float = 0.0
    lon: float = 0.0
    sog: float = 0.0
    cog: float = 0.0
    talker: str = "GP"
    scenario: str = "Simulated position"

    def validate(self):
        for label, value, low, high in [
            ("Latitude", self.lat, -90, 90), ("Longitude", self.lon, -180, 180),
            ("SOG", self.sog, 0, 100), ("COG", self.cog, 0, 359.9999)
        ]:
            if not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"{label} must be between {low} and {high}.")
        if self.talker not in ("GP", "GN"):
            raise ValueError("Talker must be GP or GN.")
        if self.scenario not in SCENARIOS:
            raise ValueError("Invalid scenario.")

def coordinate(value, is_lat):
    """Decimal signed degrees to degrees/minutes + hemisphere, without 60-minute rollover."""
    maximum = 90 if is_lat else 180
    if not math.isfinite(value) or abs(value) > maximum:
        raise ValueError("Coordinate out of range.")
    total = (Decimal(str(abs(value))) * 60).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    deg = int(total // 60)
    minute = total - deg * 60
    return f"{deg:0{2 if is_lat else 3}d}{minute:07.4f}", (
        ("N" if value >= 0 else "S") if is_lat else ("E" if value >= 0 else "W")
    )

def checksum(body):
    result = 0
    for byte in body.encode("ascii"):
        result ^= byte
    return f"{result:02X}"

def frame(fields):
    body = ",".join(fields)
    wire = f"${body}*{checksum(body)}\r\n"
    if len(wire.encode("ascii")) > 82:
        raise ValueError("Sentence exceeds 82-byte NMEA 0183 limit.")
    return wire

def make_sentences(data, enabled=SENTENCES, now=None):
    """Only simulator/no-fix modes, never autonomous or differential position."""
    data.validate()
    if data.scenario == "Signal interruption":
        return []
    if not enabled or any(s not in SENTENCES for s in enabled):
        raise ValueError("Choose at least one supported sentence.")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Clock must include timezone.")
    now = now.astimezone(timezone.utc)
    tm, day = now.strftime("%H%M%S") + ".00", now.strftime("%d%m%y")
    lat, ns = coordinate(data.lat, True)
    lon, ew = coordinate(data.lon, False)
    sim = data.scenario == "Simulated position"
    if not sim:
        lat = ns = lon = ew = ""
    mode = "S" if sim else "N"
    speed = f"{data.sog:.1f}" if sim else ""
    cog = f"{data.cog % 360:.1f}" if sim else ""
    if cog == "360.0":
        cog = "0.0"
    kmh = f"{data.sog * 1.852:.1f}" if sim else ""
    # RMC/GLL status intentionally V for simulator and invalid mode.
    # GGA quality 8 is simulator; quality 0 is no fix. No satellites claimed.
    records = {
        "GGA": [tm,lat,ns,lon,ew,"8" if sim else "0","00","","","M","","M","",""],
        "RMC": [tm,"V",lat,ns,lon,ew,speed,cog,day,"","",mode],
        "GLL": [lat,ns,lon,ew,tm,"V",mode],
        "VTG": [cog,"T","","M",speed,"N",kmh,"K",mode],
        # ZDA only communicates computer UTC; no simulation status field in this sentence.
        "ZDA": [tm,now.strftime("%d"),now.strftime("%m"),now.strftime("%Y"),"00","00"],
    }
    return [frame([data.talker + s, *records[s]]) for s in SENTENCES if s in enabled]

def inspect_sentence(raw):
    """Return checksum result and a compact diagnostic, without assuming valid data."""
    line = raw.strip()
    if not line.startswith(("$", "!")):
        return "UNFRAMED", "Not an NMEA sentence"
    body, sep, supplied = line[1:].rpartition("*")
    if not sep or not re.fullmatch(r"[0-9A-Fa-f]{2}", supplied):
        return "NO CHECKSUM", "Missing/malformed checksum"
    try:
        if checksum(body) != supplied.upper():
            return "BAD CHECKSUM", "Check serial settings and wiring"
    except UnicodeEncodeError:
        return "BAD DATA", "Non-ASCII character"
    fields = body.split(",")
    typ = fields[0][-3:]
    try:
        if typ == "GGA":
            q = {"0":"No fix","1":"GPS fix","2":"Differential","4":"RTK fixed","5":"RTK float","6":"Estimated","7":"Manual","8":"Simulation"}
            detail = f"GGA quality {fields[6]} ({q.get(fields[6], 'Other')}); satellites {fields[7] or 'unknown'}"
        elif typ == "RMC":
            detail = f"RMC status {fields[2]}; mode {fields[12] if len(fields)>12 else 'not supplied'}"
        elif typ == "GLL":
            detail = f"GLL status {fields[6]}; mode {fields[7] if len(fields)>7 else 'not supplied'}"
        elif typ == "VTG":
            detail = f"VTG mode {fields[9] if len(fields)>9 else 'not supplied'}"
        elif typ == "GSV":
            detail = f"GSV satellites in view: {fields[3]}"
        elif typ == "GSA":
            detail = f"GSA fix type: {fields[2]}"
        else:
            detail = typ
    except IndexError:
        detail = f"{typ}: incomplete fields"
    return "OK", detail
