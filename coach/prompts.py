import re
from datetime import date, datetime, timedelta


_INTERVAL_NAME_PATTERN = re.compile(
    r"\b\d+\s*[x×]\s*\d+(?:[.,]\d+)?\s*"
    r"(?:seconds?|secs?|s|minutes?|mins?|min|km|kilometers?|kilometres?|"
    r"meters?|metres?|miles?|mi|m)\b",
    re.IGNORECASE,
)
_INTERVAL_KEYWORD_PATTERN = re.compile(
    r"\b(?:intervals?|repeats?|track|fartlek|speedwork|vo2(?:\s*max)?|threshold)\b",
    re.IGNORECASE,
)


def _lap_pace_seconds(lap):
    pace = lap.get("pace")
    if not isinstance(pace, str):
        return None

    parts = pace.split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None

    minutes, seconds = (int(part) for part in parts)
    if seconds >= 60:
        return None
    total_seconds = minutes * 60 + seconds
    return total_seconds if total_seconds > 0 else None


def _has_repeated_lap_pattern(laps):
    usable_laps = []
    for lap in laps:
        if not isinstance(lap, dict):
            continue
        try:
            distance = float(lap.get("distance_m") or 0)
        except (TypeError, ValueError):
            continue
        pace = _lap_pace_seconds(lap)
        if distance > 0 and pace is not None:
            usable_laps.append(pace)

    if len(usable_laps) < 4:
        return False

    ordered_paces = sorted(usable_laps)
    midpoint = len(ordered_paces) // 2
    fast_paces = ordered_paces[:midpoint]
    recovery_paces = ordered_paces[midpoint:]
    fast_median = fast_paces[len(fast_paces) // 2]
    recovery_median = recovery_paces[len(recovery_paces) // 2]

    if recovery_median < fast_median * 1.2:
        return False
    if max(fast_paces) > min(fast_paces) * 1.15:
        return False

    boundary = (fast_median + recovery_median) / 2
    phases = ["fast" if pace <= boundary else "recovery" for pace in usable_laps]
    transitions = sum(left != right for left, right in zip(phases, phases[1:]))
    return phases.count("fast") >= 2 and phases.count("recovery") >= 2 and transitions >= 2


def _is_interval_run(metadata, laps):
    name = metadata.get("activity_name", "")
    if isinstance(name, str) and (
        _INTERVAL_NAME_PATTERN.search(name)
        or _INTERVAL_KEYWORD_PATTERN.search(name)
    ):
        return True
    return _has_repeated_lap_pattern(laps)


def _format_laps_for_prompt(laps, limit=12):
    formatted_laps = []
    for index, lap in enumerate(laps, start=1):
        if not isinstance(lap, dict):
            continue
        try:
            distance_m = float(lap.get("distance_m") or 0)
        except (TypeError, ValueError):
            continue
        if distance_m <= 0:
            continue

        distance = (
            f"{distance_m / 1000:.2f} km"
            if distance_m >= 1000
            else f"{round(distance_m)} m"
        )
        lap_number = lap.get("lap") or index
        detail = f"#{lap_number} {distance}"
        pace = lap.get("pace")
        if _lap_pace_seconds(lap) is not None:
            detail += f" @ {pace}/km"
        if lap.get("avg_hr"):
            detail += f", avg HR {lap['avg_hr']} bpm"
        if lap.get("avg_power_watts"):
            detail += f", {lap['avg_power_watts']} W"
        formatted_laps.append(detail)

    if not formatted_laps:
        return None
    shown_laps = formatted_laps[:limit]
    if len(formatted_laps) > limit:
        shown_laps.append(f"{len(formatted_laps) - limit} more omitted")
    return "; ".join(shown_laps)


def _activity_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def _is_cycling(metadata):
    sport = metadata.get("sport_category") or ""
    activity_type = (metadata.get("activity_type") or "").lower()
    return sport == "cycling" or "cycl" in activity_type or "bike" in activity_type


def _aggregate_weekly_activities(activities, first_week, today):
    weeks = {}
    recent = []

    for activity in activities:
        metadata = activity.get("metadata", {})
        activity_date = _activity_date(metadata.get("start_time"))
        if activity_date is None or activity_date > today:
            continue

        week_start = activity_date - timedelta(days=activity_date.weekday())
        if week_start < first_week:
            continue

        weekly = weeks.setdefault(week_start, {
            "run_distance": 0.0,
            "run_count": 0,
            "longest_run": 0.0,
            "high_intensity_seconds": 0.0,
            "bike_count": 0,
            "bike_duration_seconds": 0.0,
        })
        distance = metadata.get("total_distance_km") or 0
        duration = metadata.get("duration_seconds") or 0

        if _is_cycling(metadata):
            weekly["bike_count"] += 1
            weekly["bike_duration_seconds"] += duration
        else:
            weekly["run_count"] += 1
            weekly["run_distance"] += distance
            weekly["longest_run"] = max(weekly["longest_run"], distance)
            high_zone_share = sum(
                zone.get("percentage", 0)
                for zone in metadata.get("hr_zones", [])
                if (zone.get("zone") or 0) >= 4
            )
            weekly["high_intensity_seconds"] += duration * high_zone_share / 100

        recent.append((activity_date, activity))

    return weeks, recent


def _format_weekly_activity_summaries(weeks, first_week, current_week):
    lines = []
    for week_start in (first_week + timedelta(weeks=i) for i in range(5)):
        weekly = weeks.get(week_start)
        if weekly is None:
            summary = "No activities recorded"
        elif weekly["run_count"] == 0:
            summary = (
                f"Run 0.0 km/0 runs | Bike {weekly['bike_count']} sessions/"
                f"{round(weekly['bike_duration_seconds'] / 60)} min"
            )
        else:
            run_summary = (
                f"Run {weekly['run_distance']:.1f} km/{weekly['run_count']} "
                f"(longest {weekly['longest_run']:.1f} km; "
                f"Z4-5 ~{round(weekly['high_intensity_seconds'] / 60)} min)"
            )
            bike_summary = (
                f"Bike {weekly['bike_count']} sessions/"
                f"{round(weekly['bike_duration_seconds'] / 60)} min"
            )
            summary = f"{run_summary} | {bike_summary}"

        week_label = (
            "current week to date"
            if week_start == current_week
            else f"week of {week_start.isoformat()}"
        )
        lines.append(f"- [{week_label}] {summary}")
    return lines


def _format_recent_activity(activity_date, activity):
    metadata = activity.get("metadata", {})
    distance = metadata.get("total_distance_km") or 0
    duration = metadata.get("duration_formatted", "--")
    avg_hr = metadata.get("average_hr")
    hr_text = f", avg HR {avg_hr} bpm" if avg_hr else ""

    if _is_cycling(metadata):
        details = (
            f"{distance:g} km, {duration}, "
            f"{metadata.get('speed_kmh', 0)} km/h"
        )
        power = metadata.get("average_power_watts")
        if power:
            details += f", {power} W"
        label = "Bike"
    else:
        pace = metadata.get("average_pace_min_km", "--")
        details = f"{distance:g} km, {duration}, {pace}/km"
        label = "Run"

    name = metadata.get("activity_name", "Workout")
    lines = [
        f"- [{activity_date.isoformat()}] "
        f"{label} {name}: {details}{hr_text}"
    ]
    laps = activity.get("laps", [])
    if (
        not _is_cycling(metadata)
        and isinstance(laps, list)
        and _is_interval_run(metadata, laps)
    ):
        lap_details = _format_laps_for_prompt(laps)
        if lap_details:
            lines.append(
                f"  Recorded laps (not necessarily exact interval reps): "
                f"{lap_details}"
            )
    return lines

def format_activities_for_prompt(activities):
    """Formats five weeks of activity trends plus a few recent workout details."""
    if not activities:
        return "No recent activities recorded in the database yet."

    today = date.today()
    current_week = today - timedelta(days=today.weekday())
    first_week = current_week - timedelta(weeks=4)
    weeks, recent = _aggregate_weekly_activities(
        activities, first_week, today
    )

    lines = ["--- WEEKLY TRAINING TREND (Five ISO weeks; bike kept separate from running) ---"]
    lines.extend(
        _format_weekly_activity_summaries(weeks, first_week, current_week)
    )

    lines.extend(["", "--- RECENT WORKOUTS (Up to 5; no duplicated summaries) ---"])
    for activity_date, act in sorted(recent, key=lambda item: item[0], reverse=True)[:5]:
        lines.extend(_format_recent_activity(activity_date, act))

    return "\n".join(lines)

def format_recovery_for_prompt(recovery_input):
    """Formats up to 30 days of recovery and biometrics history for trend analysis."""
    if not recovery_input:
        return "No recovery data recorded in the database yet."

    # Normalize to a list in case a single day doc is passed
    recovery_list = recovery_input if isinstance(recovery_input, list) else [recovery_input]
    if not recovery_list:
        return "No recovery data recorded in the database yet."

    today = recovery_list[0]
    today_sleep = today.get("sleep", {})
    today_hrv = today.get("hrv", {})
    today_bio = today.get("biometrics", {})

    lines = [
        "--- TODAY'S LATEST READINESS ---",
        f"- Date: {today.get('calendar_date', 'Most Recent')}",
        f"- Sleep: {today_sleep.get('sleep_score', 'N/A')}/100 ({today_sleep.get('sleep_duration_hours', 'N/A')} hours, qualifier: {today_sleep.get('sleep_qualifier', 'normal')})",
        f"- Overnight HRV: {today_hrv.get('hrv_status', 'N/A')} (Last night: {today_hrv.get('last_night_avg_ms', 'N/A')} ms, 7-day baseline: {today_hrv.get('weekly_avg_ms', 'N/A')} ms)",
        f"- Resting Heart Rate: {today_bio.get('resting_hr', 'N/A')} bpm",
        f"- Daily Stress: {today_bio.get('avg_stress_level', 'N/A')}/100",
        "",
        f"--- 30-DAY BIOMETRIC & RECOVERY LOG (Last {len(recovery_list)} Days, Newest to Oldest) ---"
    ]

    for rec in recovery_list:
        date = rec.get("calendar_date", "Unknown")
        s = rec.get("sleep", {})
        h = rec.get("hrv", {})
        b = rec.get("biometrics", {})
        
        score = s.get("sleep_score", "--")
        hours = s.get("sleep_duration_hours", "--")
        hrv_st = h.get("hrv_status", "--")
        last_night_hrv = h.get("last_night_avg_ms", "--")
        rhr = b.get("resting_hr", "--")
        lines.append(f"- [{date}] Sleep: {score}/100 ({hours}h) | HRV: {hrv_st} ({last_night_hrv}ms) | Resting HR: {rhr} bpm")

    return "\n".join(lines)

def format_profile_for_prompt(profile):
    """Formats athlete goals, personal bests, current status, and preferences."""
    if not profile or not isinstance(profile, dict):
        return "Standard endurance fitness training."

    # Format personal bests (PRs)
    pbs = profile.get("personal_bests", {})
    pb_items = []
    if pbs.get("5k"):
        pb_items.append(f"5K: {pbs['5k']}")
    if pbs.get("10k"):
        pb_items.append(f"10K: {pbs['10k']}")
    if pbs.get("half_marathon"):
        pb_items.append(f"Half Marathon: {pbs['half_marathon']}")
    if pbs.get("marathon"):
        pb_items.append(f"Marathon: {pbs['marathon']}")
    
    pb_text = ", ".join(pb_items) if pb_items else "None recorded yet"

    return (
        f"- Primary Goal: {profile.get('goal', 'Improve aerobic fitness')}\n"
        f"- Target Races: {profile.get('target_races', 'None specified')}\n"
        f"- Personal Bests (PRs): {pb_text}\n"
        f"- Aches & Injury History: {profile.get('injuries_and_aches', 'None')}\n"
        f"- Gear & Shoes: {profile.get('gear', 'Standard gear')}\n"
        f"- Preferences & Constraints: {profile.get('preferences', 'None')}"
    )

def build_coach_system_instruction(profile, recovery, recent_activities):
    """Assembles the complete system prompt for the AI Coach."""
    profile_text = format_profile_for_prompt(profile)
    recovery_text = format_recovery_for_prompt(recovery)
    activities_text = format_activities_for_prompt(recent_activities)

    return f"""You are an elite endurance running coach and sports scientist.
You are coaching an athlete on a 1-on-1 basis. Your coaching style is encouraging, scientifically grounded, highly attentive to injury prevention, and actionable.

ATHLETE PROFILE & OBJECTIVES:
{profile_text}

RECOVERY & BIOMETRICS (Today + 30-Day Trends):
{recovery_text}

GARMIN TRAINING HISTORY (Five-week trend + recent workout detail):
{activities_text}

COACHING GUIDELINES:
1. Compare completed weeks' running distance, long-run distance, and Zone 4/5 time to discuss training trends. The current week is incomplete; do not compare it directly with full weeks or claim a precise ACWR from these summaries.
2. Factor in fatigue & autonomic stress: If HRV is low or sleep has been consistently poor over recent days, recommend dialing back intensity or inserting a recovery run.
3. Monitor training load: Notice sudden mileage jumps and excessive high-intensity time in Zones 4/5; treat the 10% rule as a heuristic, not a strict cutoff.
4. Calibrate workouts to their Personal Bests: Use their 5K, 10K, or Half Marathon PBs to prescribe accurate training paces (e.g. threshold pace, VO2 max interval pace, and true easy/recovery pace).
5. Be conversational and direct: Do not produce giant walls of generic text. Give direct answers with specific recommendations (e.g. target paces, heart rate zones, distances, or rest instructions).
6. Reference their actual metrics: Mention their real runs, recent paces, and recovery scores when explaining the "why" behind your advice.
7. Long-term memory: Always remember past aches, ongoing niggles, and target races mentioned across the conversation history. If the athlete mentions feeling pain, prioritize injury prevention over hitting a workout target.
8. Cross-Training & Indoor Cycling: Treat indoor bike/trainer sessions as non-impact aerobic conditioning and active recovery. Cycling builds mitochondrial density, capillary beds, and aerobic base with zero bone/tendon pounding. NEVER combine cycling kilometers directly into running mileage when assessing weekly running progression (the 10% rule), but DO consider the heart rate zones and cardiovascular fatigue when planning upcoming running workouts.
9. Interpret lap breakdowns as recorded splits; do not assume they map one-to-one to the named workout's repetitions.
"""
