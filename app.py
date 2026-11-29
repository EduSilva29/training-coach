import streamlit as st

from auth import require_login
from db import (
    get_chat_history,
    clear_chat_history,
    get_athlete_profile,
    update_athlete_profile,
    get_latest_recovery,
)
from coach import ask_coach


def render_recovery(recovery):
    st.subheader("📊 Today's Readiness")

    if not recovery:
        st.info(
            "No recovery data found yet. "
            "Run `python sync/sync_recovery.py` to fetch your metrics."
        )
        return

    sleep = recovery.get("sleep", {})
    hrv = recovery.get("hrv", {})
    bio = recovery.get("biometrics", {})
    hrv_status = hrv.get("hrv_status", "N/A")

    col1, col2 = st.columns(2)
    with col1:
        sleep_score = sleep.get("sleep_score")
        st.metric(
            "Sleep Score",
            f"{sleep_score}/100" if sleep_score else "N/A",
        )
        st.metric("Resting HR", f"{bio.get('resting_hr', 'N/A')} bpm")
    with col2:
        hrv_ms = hrv.get("last_night_avg_ms")
        st.metric(
            "Overnight HRV",
            f"{hrv_ms} ms" if hrv_ms else "N/A",
            help=f"Garmin HRV Status: {hrv_status}",
        )
        st.metric(
            "Sleep Hours",
            f"{sleep.get('sleep_duration_hours', 'N/A')}h",
        )

    st.caption(
        f"HRV Status: **{hrv_status}** • "
        f"Synced: **{recovery.get('calendar_date', 'Unknown')}**"
    )


def render_profile(profile):
    st.subheader("🎯 Athlete Profile & Status")

    with st.container():
        st.markdown(f"**🎯 Goal:** {profile.get('goal', 'None')}")
        st.markdown(
            f"**🏁 Target Races:** {profile.get('target_races', 'None')}"
        )

        pbs = profile.get("personal_bests", {})
        pb_items = []
        if pbs.get("5k"):
            pb_items.append(f"**5K:** {pbs['5k']}")
        if pbs.get("10k"):
            pb_items.append(f"**10K:** {pbs['10k']}")
        if pbs.get("half_marathon"):
            pb_items.append(f"**HM:** {pbs['half_marathon']}")
        if pbs.get("marathon"):
            pb_items.append(f"**M:** {pbs['marathon']}")
        if pb_items:
            st.markdown(f"⚡ **PRs:** {' • '.join(pb_items)}")

        st.markdown(
            "**🩹 Aches / Status:** "
            f"{profile.get('injuries_and_aches', 'None')}"
        )
        st.markdown(f"**👟 Gear:** {profile.get('gear', 'None')}")
        st.markdown(
            f"**🗓️ Preferences:** {profile.get('preferences', 'None')}"
        )

    return pbs


def render_profile_form(profile, pbs):
    with st.expander("✏️ Edit Profile Manually"):
        with st.form("profile_form"):
            goal = st.text_area(
                "Primary Goal",
                value=profile.get("goal", ""),
                height=68,
            )
            races = st.text_area(
                "Target Races",
                value=profile.get("target_races", ""),
                height=68,
            )

            st.markdown("**⚡ Personal Bests (PRs)**")
            pb_col1, pb_col2 = st.columns(2)
            with pb_col1:
                pb_5k = st.text_input(
                    "5K",
                    value=pbs.get("5k", ""),
                    placeholder="e.g. 18:39",
                )
                pb_10k = st.text_input(
                    "10K",
                    value=pbs.get("10k", ""),
                    placeholder="e.g. 37:54",
                )
            with pb_col2:
                pb_hm = st.text_input(
                    "Half Marathon",
                    value=pbs.get("half_marathon", ""),
                    placeholder="e.g. 1:24:22",
                )
                pb_marathon = st.text_input(
                    "Marathon",
                    value=pbs.get("marathon", ""),
                    placeholder="e.g. 3:14:25",
                )

            injuries = st.text_area(
                "Aches / Injuries / Fatigue",
                value=profile.get("injuries_and_aches", ""),
                height=75,
            )
            gear = st.text_area(
                "Gear & Shoes",
                value=profile.get("gear", ""),
                height=68,
                placeholder="e.g. Novablast 5",
            )
            preferences = st.text_area(
                "Preferences / Constraints",
                value=profile.get("preferences", ""),
                height=80,
            )

            submitted = st.form_submit_button("💾 Save Changes")
            if submitted:
                update_athlete_profile({
                    "goal": goal,
                    "target_races": races,
                    "personal_bests": {
                        "5k": pb_5k,
                        "10k": pb_10k,
                        "half_marathon": pb_hm,
                        "marathon": pb_marathon,
                    },
                    "injuries_and_aches": injuries,
                    "gear": gear,
                    "preferences": preferences,
                })
                st.success("Profile updated!")
                st.rerun()


def render_sidebar():
    with st.sidebar:
        st.title("🏃 Coach's Corner")
        if st.button("Log out"):
            st.session_state["authenticated"] = False
            st.rerun()

        render_recovery(get_latest_recovery())
        st.divider()

        profile = get_athlete_profile()
        pbs = render_profile(profile)
        render_profile_form(profile, pbs)
        st.divider()

        if st.button("🗑️ Clear Chat History"):
            clear_chat_history()
            st.session_state.messages = []
            st.rerun()


def render_chat_history(messages):
    for message in messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message.get("model"):
                st.caption(f"Model: {message['model']}")


def render_prompt_inspector(prompt_snapshot):
    if not prompt_snapshot:
        return

    with st.expander("Inspect assembled prompt"):
        st.markdown("**System instruction**")
        st.code(
            prompt_snapshot["system_instruction"],
            language="text",
        )
        st.markdown("**Conversation sent**")
        for message in prompt_snapshot["contents"]:
            role = "Assistant" if message["role"] == "model" else "User"
            for part in message["parts"]:
                st.markdown(f"**{role}**")
                st.code(part["text"], language="text")


def capture_prompt(prompt_snapshot, system_instruction, contents):
    prompt_snapshot["system_instruction"] = system_instruction
    prompt_snapshot["contents"] = contents


def render_chat():
    st.title("💬 Chat with Your Coach")
    st.caption("Powered by Garmin Connect biometrics + Google Gemini")

    messages = get_chat_history(limit=100)
    if not messages:
        messages = [{
            "role": "assistant",
            "content": (
                "👋 Hey! I'm your AI Training Coach. I have your recent "
                "Garmin workouts and recovery data loaded. "
                "What are we planning today?"
            ),
        }]
    render_chat_history(messages)

    user_prompt = st.chat_input(
        "Ask your coach "
        "(e.g., 'What should my workout be today?' "
        "or 'How is my weekly mileage?')..."
    )
    if not user_prompt:
        return

    with st.chat_message("user"):
        st.markdown(user_prompt)

    with st.chat_message("assistant"):
        prompt_snapshot = {}

        def capture(system_instruction, contents):
            capture_prompt(
                prompt_snapshot,
                system_instruction,
                contents,
            )

        with st.spinner(
            "Analyzing your fatigue, HR zones, and training history..."
        ):
            reply, model = ask_coach(
                user_prompt,
                on_prompt_ready=capture,
            )
            st.markdown(reply)
            if model:
                st.caption(f"Model: {model}")

    render_prompt_inspector(prompt_snapshot)


st.set_page_config(
    page_title="AI Endurance Coach",
    page_icon="🏃",
    layout="wide",
)

require_login()
render_sidebar()
render_chat()
