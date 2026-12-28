import streamlit as st

from backend.agnes_handbook_engine import (
    get_crop_names,
    build_handbook,
    ask_handbook,
)


def render_handbook():

    st.markdown("""
    <style>
    .hero {
        background: linear-gradient(120deg, #14532d, #22834b);
        padding: 28px;
        border-radius: 16px;
        color: white;
        margin-bottom: 22px;
    }
    .hero h1 {
        color: white;
        margin-bottom: 8px;
    }
    .hero p {
        color: #e5f5e9;
    }
    .info-card {
        background: white;
        border: 1px solid #dce8dd;
        border-radius: 12px;
        padding: 17px;
        min-height: 110px;
    }
    .info-label {
        color: #64748b;
        font-size: 13px;
    }
    .info-value {
        color: #14532d;
        font-size: 19px;
        font-weight: 700;
    }
    .stButton button {
        background-color: #176b3a;
        color: white;
        border-radius: 8px;
    }
    </style>
    """, unsafe_allow_html=True)

    st.markdown("""
    <div class="hero">
        <h1>🌱 Agnes AI Farmer Handbook</h1>
        <p>Learn how to grow your crops, one step at a time.</p>
        <p>Simple farming guidance from choosing seeds to harvesting.</p>
    </div>
    """, unsafe_allow_html=True)

    # Crop selection
    st.subheader("🌾 1. Choose your crop")

    crop_names = get_crop_names()

    requested_crop = st.session_state.pop("agnes_selected_crop", None)

    default_index = (
        crop_names.index(requested_crop)
        if requested_crop in crop_names
        else 0
    )

    crop = st.selectbox(
        "Which crop do you want to grow or learn about?",
        crop_names,
        index=default_index,
        key="agnes_handbook_crop_selector",
        help="Choose from the 63 crops available in the Agnes handbook."
    )

    handbook = build_handbook(crop)

    st.success(f"Your selected crop is: {handbook['crop_name']}")

    # Basic crop information
    st.subheader("📋 2. Know your crop")

    col1, col2, col3 = st.columns(3)

    seasons = handbook.get("suitable_seasons") or []
    if isinstance(seasons, list):
        seasons_text = ", ".join(str(s) for s in seasons) or "Check locally"
    else:
        seasons_text = str(seasons)

    water = handbook.get("water_need") or "Depends on local conditions"

    with col1:
        st.markdown(f"""
        <div class="info-card">
            <div class="info-label">Crop group</div>
            <div class="info-value">{handbook['category']}</div>
        </div>
        """, unsafe_allow_html=True)

    with col2:
        st.markdown(f"""
        <div class="info-card">
            <div class="info-label">Growing season</div>
            <div class="info-value">{seasons_text}</div>
        </div>
        """, unsafe_allow_html=True)

    with col3:
        st.markdown(f"""
        <div class="info-card">
            <div class="info-label">Water needs</div>
            <div class="info-value">{str(water).title()}</div>
        </div>
        """, unsafe_allow_html=True)

    st.info(
        "Remember: the best planting season and water needs can change "
        "depending on your village, rainfall, soil and crop variety."
    )

    # Soil explanation
    st.subheader("🌱 3. Understand your soil")

    soil = handbook["soil_ph_range"]
    minimum = soil.get("minimum")
    maximum = soil.get("maximum")

    if minimum is not None and maximum is not None:
        st.write(f"**Soil pH range in the project profile:** {minimum} to {maximum}")
    else:
        st.write("A verified soil pH range is not available in this handbook entry.")

    st.caption(
        "What is soil pH? It tells us whether soil is acidic or alkaline. "
        "A soil test helps you understand your field better."
    )

    # Crop-specific information
    st.subheader("🌿 4. Important things to watch")

    st.write(handbook["crop_specific_note"])

    st.divider()

    # Growing stages
    st.subheader("📖 5. Your crop-growing journey")

    st.write(
        "Open each step to learn what to do. Follow the steps that apply "
        "to your crop and local growing conditions."
    )

    for index, stage in enumerate(handbook["stages"]):
        with st.expander(stage["stage"], expanded=(index == 0)):
            for guidance in stage["guidance"]:
                st.markdown(f"- {guidance}")

    st.divider()

    # Progress tracking
    st.subheader("✅ 6. Track your farming progress")

    st.write("Tick each activity after completing it.")

    progress_key = f"agnes_progress_{crop}"

    if progress_key not in st.session_state:
        st.session_state[progress_key] = {}

    tasks = [
        "I checked my field and soil.",
        "I selected a suitable crop variety.",
        "I prepared my field.",
        "I arranged healthy seeds or planting material.",
        "I completed planting or sowing.",
        "I checked whether the plants are growing properly.",
        "I checked water and nutrient needs.",
        "I inspected my crop for pests and diseases.",
        "I checked whether my crop is ready for harvest.",
        "I harvested and stored my produce properly."
    ]

    completed = 0

    for index, task in enumerate(tasks):
        checked = st.checkbox(
            task,
            value=st.session_state[progress_key].get(task, False),
            key=f"agnes_task_{crop}_{index}"
        )
        st.session_state[progress_key][task] = checked

        if checked:
            completed += 1

    percentage = completed / len(tasks)

    st.progress(percentage)
    st.write(f"**Your progress: {completed} out of {len(tasks)} activities completed.**")

    if completed == len(tasks):
        st.success("Great work! You have completed all the handbook activities.")

    st.divider()

    # Agnes Q&A
    st.subheader("🤖 7. Ask Agnes AI")

    st.write(
        f"Have a question about {crop}? Ask Agnes using simple words."
    )

    with st.form("agnes_handbook_question"):
        question = st.text_input(
            "What would you like to know?",
            placeholder="Example: How do I take care of my plants?"
        )

        submitted = st.form_submit_button("Ask Agnes")

    if submitted:
        if not question.strip():
            st.warning("Please type a question first.")
        else:
            result = ask_handbook(crop, question)

            st.markdown("#### 🌱 Agnes's answer")
            st.write(result["answer"])

            st.markdown("#### Crop-specific reminder")
            st.write(handbook["crop_specific_note"])

            if result.get("sources"):
                st.caption("Reference: " + ", ".join(result["sources"]))

            st.warning(result["notice"])

    st.divider()

    # Safety and validation
    st.subheader("⚠️ Important farming reminder")

    st.warning(handbook["validation_notice"])

    st.caption(
        "Agnes AI Farmer Handbook | Educational guidance. "
        "Confirm local farming practices with your Krishi Vigyan Kendra "
        "(KVK) or agricultural officer before making important farm decisions."
    )
