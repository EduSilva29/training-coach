import unittest
from datetime import date, timedelta

from coach.prompts import format_activities_for_prompt


class FormatActivitiesForPromptTests(unittest.TestCase):
    def _activity(self, name, laps, activity_type="running"):
        return {
            "metadata": {
                "activity_name": name,
                "activity_type": activity_type,
                "start_time": date.today().isoformat(),
                "total_distance_km": 5,
                "duration_formatted": "30:00",
                "average_pace_min_km": "6:00",
            },
            "laps": laps,
        }

    def test_includes_laps_for_repetition_names_with_time_and_distance_units(self):
        laps = [
            {"lap": 1, "distance_m": 1000, "pace": "5:00", "avg_hr": 160},
            {"lap": 2, "distance_m": 400, "pace": "6:00"},
        ]
        activities = [
            self._activity("6x 2min", laps),
            self._activity("3x 2 km", laps),
        ]

        prompt_text = format_activities_for_prompt(activities)

        self.assertEqual(prompt_text.count("Recorded laps (not necessarily exact interval reps):"), 2)
        self.assertIn("#1 1.00 km @ 5:00/km, avg HR 160 bpm; #2 400 m @ 6:00/km", prompt_text)

    def test_limits_lap_details_and_omits_invalid_laps(self):
        laps = [
            {"lap": index, "distance_m": 400, "pace": "5:00"}
            for index in range(1, 15)
        ]
        laps.append({"lap": 15, "distance_m": 0, "pace": "5:00"})

        prompt_text = format_activities_for_prompt([
            self._activity("6 x 400 m", laps),
        ])

        self.assertIn("#12 400 m @ 5:00/km", prompt_text)
        self.assertIn("2 more omitted", prompt_text)
        self.assertNotIn("#13 400 m", prompt_text)
        self.assertNotIn("#15 400 m", prompt_text)

    def test_includes_laps_for_repeated_pace_pattern_but_not_steady_runs_or_bikes(self):
        interval_laps = [
            {"lap": 1, "distance_m": 800, "pace": "4:30"},
            {"lap": 2, "distance_m": 400, "pace": "6:30"},
            {"lap": 3, "distance_m": 810, "pace": "4:35"},
            {"lap": 4, "distance_m": 400, "pace": "6:25"},
        ]
        steady_laps = [
            {"lap": 1, "distance_m": 1000, "pace": "5:00"},
            {"lap": 2, "distance_m": 1000, "pace": "5:05"},
            {"lap": 3, "distance_m": 1000, "pace": "5:10"},
            {"lap": 4, "distance_m": 1000, "pace": "5:15"},
        ]
        activities = [
            self._activity("Workout", interval_laps),
            self._activity("Easy Run", steady_laps),
            self._activity("Bike 6x 2min", interval_laps, activity_type="indoor_cycling"),
        ]

        prompt_text = format_activities_for_prompt(activities)

        self.assertEqual(prompt_text.count("Recorded laps (not necessarily exact interval reps):"), 1)
        recent_lines = prompt_text.split("--- RECENT WORKOUTS", 1)[1].splitlines()
        for index, line in enumerate(recent_lines[:-1]):
            if "Easy Run:" in line or "Bike Bike 6x 2min:" in line:
                self.assertFalse(recent_lines[index + 1].startswith("  Recorded laps"))

    def test_summarizes_weekly_trends_and_limits_recent_details(self):
        today = date.today()
        current_week = today - timedelta(days=today.weekday())
        previous_week = current_week - timedelta(weeks=1)
        first_week = current_week - timedelta(weeks=4)

        activities = []
        for index in range(6):
            activities.append({
                "metadata": {
                    "activity_name": f"Run {index}",
                    "activity_type": "running",
                    "start_time": today.isoformat(),
                    "total_distance_km": index + 1,
                    "duration_seconds": 600,
                    "duration_formatted": "10:00",
                    "average_pace_min_km": "5:00",
                    "average_hr": 150,
                    "hr_zones": [{"zone": 4, "percentage": 10}],
                },
                "llm_summary": "Duplicated details that should not be sent",
            })

        activities.extend([
            {
                "metadata": {
                    "activity_name": "Bike",
                    "activity_type": "indoor_cycling",
                    "start_time": (previous_week + timedelta(days=1)).isoformat(),
                    "total_distance_km": 20,
                    "duration_seconds": 3600,
                    "duration_formatted": "1:00:00",
                    "speed_kmh": 20,
                },
            },
            {
                "metadata": {
                    "activity_name": "Outside history",
                    "activity_type": "running",
                    "start_time": (first_week - timedelta(days=1)).isoformat(),
                    "total_distance_km": 100,
                },
            },
        ])

        prompt_text = format_activities_for_prompt(activities)

        self.assertIn("Run 21.0 km/6 (longest 6.0 km; Z4-5 ~6 min)", prompt_text)
        self.assertIn("Bike 1 sessions/60 min", prompt_text)
        self.assertIn("current week to date", prompt_text)
        self.assertIn("Run 0.0 km/0 runs", prompt_text)
        self.assertIn("Run 4:", prompt_text)
        self.assertNotIn("Run 5:", prompt_text)
        self.assertNotIn("Outside history", prompt_text)
        self.assertNotIn("Duplicated details", prompt_text)

    def test_empty_activities_has_clear_message(self):
        self.assertEqual(
            format_activities_for_prompt([]),
            "No recent activities recorded in the database yet.",
        )


if __name__ == "__main__":
    unittest.main()
