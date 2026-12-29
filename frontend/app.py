from __future__ import annotations
from historical_assessment import render as render_historical_assessment


import json
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ledger_sync import supabase_sync_enabled
from backend.live_market import fetch_live_mandi_price
from backend.pipeline import analyze_plot, analyze_crop_rotation, approve_crop, simulate_crop
from backend.step3_ledger import connect as connect_ledger
from backend.value_addition import build_final_verdict, commit_subproduct_plan
from frontend import storage
from frontend.agnes_explainer import build_agnes_full_playbook, explain_crop
from frontend.agnes_crop_handbook import render_handbook


st.set_page_config(
    page_title="AgroTrace AI | Farm Intelligence",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="expanded",
)
DATA = ROOT / "data"

INDIAN_STATES = [
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chhattisgarh",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
]

STATE_BY_REGION_FALLBACK = {
    "hassan": "Karnataka",
    "davangere": "Karnataka",
    "davanagere": "Karnataka",
    "bengaluru": "Karnataka",
    "bangalore": "Karnataka",
    "mysuru": "Karnataka",
    "mysore": "Karnataka",
    "mandya": "Karnataka",
    "chitradurga": "Karnataka",
    "belagavi": "Karnataka",
    "dharwad": "Karnataka",
    "ballari": "Karnataka",
    "kalaburagi": "Karnataka",
    "chikkamagaluru": "Karnataka",
    "dakshina kannada": "Karnataka",
    "pune": "Maharashtra",
    "nashik": "Maharashtra",
    "nagpur": "Maharashtra",
    "coimbatore": "Tamil Nadu",
    "madurai": "Tamil Nadu",
    "guntur": "Andhra Pradesh",
    "warangal": "Telangana",
    "ludhiana": "Punjab",
    "jaipur": "Rajasthan",
    "indore": "Madhya Pradesh",
    "ahmedabad": "Gujarat",
    "lucknow": "Uttar Pradesh",
}


@st.cache_data(show_spinner=False)
def read_json(name: str):
    with (DATA / name).open(encoding="utf-8") as f:
        return json.load(f)


PLOT_PRESETS = read_json("plots_and_soil_presets.json")
SAMPLE = read_json("sample_step2_output.json")
SAMPLE_CROPS = SAMPLE.get("candidate_crops", [])
HANDBOOK_CROPS = read_json("handbook_crop_catalog.json")

st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap');
:root{--forest:#176443;--deep:#123d2d;--mint:#eaf3e9;--ink:#111111;--muted:#2c3530;--line:#cbd7cc}
html,body,[class*="css"]{font-family:'DM Sans',sans-serif;color:#111111 !important}
.stApp{background:#f4f6f2 !important;color:#111111 !important}
[data-testid="stHeader"]{background:rgba(244,246,242,0.95) !important;color:#111111 !important}
.block-container{max-width:1500px;padding-top:1.5rem;padding-bottom:2rem}
[data-testid="stSidebar"]{background:#fbfcfa !important;border-right:1px solid var(--line);color:#111111 !important}
[data-testid="stSidebar"]>div:first-child{padding-top:1.2rem}
[data-testid="stSidebar"] [data-testid="stRadio"]>label{display:none}
[data-testid="stSidebar"] [role="radiogroup"]{gap:4px}
[data-testid="stSidebar"] [role="radiogroup"] label{padding:9px 11px;border-radius:11px;color:#111111 !important;border:1px solid transparent;font-weight:600}
[data-testid="stSidebar"] [role="radiogroup"] label p{color:#111111 !important}
[data-testid="stSidebar"] [role="radiogroup"] label:hover{background:#edf4ed;color:#175c3e !important}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked){background:#e8f2e9;color:#155b3d !important;border-color:#d5e7d7}

h1,h2,h3,h4{font-family:'Manrope',sans-serif;color:#111111 !important;letter-spacing:-.025em}
h1{font-weight:800}
[data-testid="stMarkdownContainer"] p,[data-testid="stMarkdownContainer"] li,[data-testid="stMarkdownContainer"] span{color:#111111 !important}
[data-testid="stCaptionContainer"] p{color:#2c3530 !important;font-weight:500}

[data-testid="stWidgetLabel"] label,[data-testid="stWidgetLabel"] p,.stTextInput label,.stNumberInput label,.stSelectbox label,.stMultiSelect label,.stTextArea label,.stRadio>label,.stSlider label{color:#111111 !important;font-weight:700 !important;opacity:1 !important}
[data-baseweb="input"],[data-baseweb="base-input"],[data-baseweb="textarea"],[data-baseweb="select"]>div,[data-baseweb="select"] div[class*="control"]{background:#ffffff !important;border:1.5px solid #9eb3a3 !important;border-radius:10px !important;color:#111111 !important}
[data-baseweb="input"] input,[data-baseweb="textarea"] textarea,[data-baseweb="select"] span,[data-baseweb="select"] div,[data-baseweb="select"] input{color:#111111 !important;-webkit-text-fill-color:#111111 !important}
[data-baseweb="select"] svg{fill:#111111 !important;color:#111111 !important}
[data-baseweb="input"] input::placeholder,[data-baseweb="textarea"] textarea::placeholder{color:#555555 !important;-webkit-text-fill-color:#555555 !important;opacity:1 !important}
.stNumberInput button{background:#eef3ee !important;color:#111111 !important;border-color:#cbd7cc !important}
[data-baseweb="popover"],[data-baseweb="popover"] ul,[role="listbox"]{background:#ffffff !important;color:#111111 !important;border:1px solid #cbd7cc !important}
[role="option"],[role="option"] div,[role="option"] span{background:#ffffff !important;color:#111111 !important}
[role="option"]:hover,[aria-selected="true"]{background:#e8f2e9 !important;color:#111111 !important}
[data-baseweb="tag"]{background:#e4f2e7 !important;color:#111111 !important;border:1px solid #b8d8be !important}
[data-baseweb="tag"] span{color:#111111 !important}
[data-testid="stChatInput"],[data-testid="stChatInput"] textarea{background:#ffffff !important;color:#111111 !important;-webkit-text-fill-color:#111111 !important;border-color:#9eb3a3 !important}

[data-testid="stMetric"]{background:#ffffff !important;border:1px solid var(--line);padding:16px 17px;border-radius:16px;box-shadow:0 3px 14px #1c392608}
[data-testid="stMetricLabel"],[data-testid="stMetricLabel"] p{color:#111111 !important;font-weight:700 !important}
[data-testid="stMetricValue"],[data-testid="stMetricValue"] *,[data-testid="stMetricDelta"],[data-testid="stMetricDelta"] *{color:#111111 !important;-webkit-text-fill-color:#111111 !important;font-family:'Manrope',sans-serif}
[data-testid="stMetricValue"]{font-size:1.45rem !important;line-height:1.15 !important;white-space:nowrap !important;overflow:hidden !important;text-overflow:ellipsis !important}
div.stButton>button,div.stFormSubmitButton>button{border-radius:11px;font-weight:700;min-height:2.65rem;background:#ffffff !important;border:1.5px solid #9eb3a3 !important;color:#111111 !important}
div.stButton>button p{color:#111111 !important}
div.stButton>button:hover{background:#edf4ed !important;border-color:#176443 !important;color:#111111 !important}
div.stButton>button[kind="primary"],div.stFormSubmitButton>button[kind="primary"]{background:#176443 !important;border:1px solid #176443 !important;color:#ffffff !important}
div.stButton>button[kind="primary"] p,div.stFormSubmitButton>button[kind="primary"] p{color:#ffffff !important}

[data-testid="stExpander"]{background:#ffffff !important;border:1px solid #cbd7cc !important;border-radius:13px}
[data-testid="stExpander"] details,[data-testid="stExpander"] summary{background:#ffffff !important;color:#111111 !important}
[data-testid="stExpander"] summary p,[data-testid="stExpander"] summary span,[data-testid="stExpander"] svg{color:#111111 !important;fill:#111111 !important;font-weight:700}

[data-testid="stAlert"]{background:#eef7f0 !important;border:1px solid #b8d8be !important;color:#111111 !important}
[data-testid="stAlert"] p,[data-testid="stAlert"] div{color:#111111 !important}

[data-testid="stPlotlyChart"]{background:#ffffff !important;border:1px solid #cbd7cc;border-radius:15px;padding:8px}
[data-testid="stForm"]{background:#ffffff !important;border:1px solid #cbd7cc;border-radius:16px;padding:18px}

.hero{background:linear-gradient(115deg,#123d2d,#1b704b 62%,#3a9161);padding:27px 30px;border-radius:20px;color:white;margin-bottom:19px;box-shadow:0 10px 28px #144e311f;position:relative;overflow:hidden}
.hero h1{color:white !important;font-size:2rem;margin:0 0 7px}.hero p{color:#dceee1 !important;margin:0;font-size:.97rem}.eyebrow{color:#b8ddc4 !important;text-transform:uppercase;letter-spacing:.13em;font-size:.7rem;font-weight:800;margin-bottom:8px}
.panel{background:#ffffff !important;border:1px solid #cbd7cc;border-radius:16px;padding:17px 18px;height:100%;box-shadow:0 3px 14px #1c392608}.panel-title{color:#111111 !important;font-family:'Manrope';font-size:1rem;font-weight:800;margin-bottom:5px}.muted{color:#2c3530 !important;font-size:.82rem}
.brand-mark{background:linear-gradient(145deg,#21885a,#105137);width:43px;height:43px;display:flex;align-items:center;justify-content:center;border-radius:13px;color:white !important;font-size:1.4rem}
.profile-chip{background:#edf5ee;border:1px solid #dfebdf;border-radius:12px;padding:10px 12px;color:#111111 !important}
.auth-hero{background:linear-gradient(145deg,#103d2b,#248458);border-radius:19px;padding:32px;color:white;min-height:430px;display:flex;flex-direction:column;justify-content:space-between}
.auth-hero h1{color:white !important;font-size:2.35rem;line-height:1.1}.auth-hero p{color:#dceee3 !important}
.small-label{font-size:.7rem;letter-spacing:.12em;font-weight:800;color:#111111 !important;text-transform:uppercase}
.status-live{display:inline-block;background:#e4f4ea;color:#145c3c !important;border:1px solid #bfe3cc;border-radius:20px;padding:4px 9px;font-size:.72rem;font-weight:700}
.status-sample{display:inline-block;background:#fff4dc;color:#5c3d0c !important;border:1px solid #f1dfb8;border-radius:20px;padding:4px 9px;font-size:.72rem;font-weight:700}
.crop-tile{background:#ffffff !important;border:1px solid var(--line);border-radius:15px;padding:16px;height:100%;overflow:hidden;overflow-wrap:anywhere;color:#111111 !important}
footer{visibility:hidden}
@media(max-width:800px){.block-container{padding-left:1rem;padding-right:1rem}.hero{padding:22px}.hero h1{font-size:1.55rem}.auth-hero{min-height:260px}.auth-hero h1{font-size:1.8rem}}
</style>
""",
    unsafe_allow_html=True,
)


# ---------- Helpers ----------
def _norm_crop_key(val: str | None) -> str:
    base = (val or "").split("(")[0].split("/")[0]
    return "".join(ch for ch in base.strip().lower() if ch.isalnum())


def _infer_state(farm: dict) -> str:
    if farm.get("state"):
        return str(farm["state"]).strip()
    reg = str(farm.get("region") or "").strip().lower()
    if reg in STATE_BY_REGION_FALLBACK:
        return STATE_BY_REGION_FALLBACK[reg]
    pid = str(farm.get("plot_id") or "").strip().upper()
    prefix_map = {
        "KA-": "Karnataka",
        "MH-": "Maharashtra",
        "TN-": "Tamil Nadu",
        "AP-": "Andhra Pradesh",
        "TS-": "Telangana",
        "TG-": "Telangana",
        "PB-": "Punjab",
        "RJ-": "Rajasthan",
        "MP-": "Madhya Pradesh",
        "GJ-": "Gujarat",
        "UP-": "Uttar Pradesh",
        "KL-": "Kerala",
        "HR-": "Haryana",
        "WB-": "West Bengal",
        "OR-": "Odisha",
        "OD-": "Odisha",
        "BR-": "Bihar",
        "CG-": "Chhattisgarh",
    }
    for pref, st_name in prefix_map.items():
        if pid.startswith(pref):
            return st_name
    return "Karnataka"


def _fmt_inr_compact(val: float | int | None) -> str:
    if val is None:
        return "Over budget"
    p_val = float(val)
    sign = "-" if p_val < 0 else ""
    mag = abs(p_val)
    if mag >= 1_00_00_000:
        return f"{sign}₹{mag / 1_00_00_000:.2f}Cr"
    if mag >= 1_00_000:
        return f"{sign}₹{mag / 1_00_000:.2f}L"
    if mag >= 10_000:
        return f"{sign}₹{mag / 1_000:.1f}k"
    return f"{sign}₹{mag:,.0f}"


def _extract_fit_score(*dicts: dict) -> float:
    for d in dicts:
        if not isinstance(d, dict):
            continue
        for key in ("fit_score", "agronomic_fit", "suitability_score", "fit"):
            val = d.get(key)
            if val is not None:
                fval = float(val)
                if fval > 0.0:
                    return fval / 100.0 if fval > 1.0 else min(1.0, fval)
        for pct_key in ("overall_score_pct", "fit_score_pct", "suitability_pct", "fit_pct"):
            val = d.get(pct_key)
            if val is not None:
                fval = float(val)
                if fval > 0.0:
                    return min(1.0, fval / 100.0)
    return 0.0


@st.cache_data(ttl=15, show_spinner=False)
def get_user_farms(user_id: int) -> list[dict]:
    return storage.get_farms(user_id)


@st.cache_data(ttl=180, show_spinner=False)
def _fetch_sidebar_probe_price(crop_name: str, state: str, refresh_nonce: int = 0) -> dict:
    return fetch_live_mandi_price(crop_name, state=state, force_refresh=bool(refresh_nonce))


def clear_runtime_caches() -> None:
    for fn_name in (
        "run_live_analysis",
        "_fetch_ledger_population_cached",
        "_fetch_sidebar_probe_price",
        "_simulate_cached",
        "_explain_cached",
        "get_user_farms",
    ):
        fn = globals().get(fn_name)
        if fn is not None and hasattr(fn, "clear"):
            fn.clear()


# ---------- Authentication ----------
def auth_view():
    left, right = st.columns([1.05, 0.95], gap="large")
    with left:
        st.markdown(
            "<div class='auth-hero'><div><div style='font-size:1.8rem;font-weight:800'>🌱 AgroTrace AI</div>"
            "<div class='small-label' style='color:#b8ddc4 !important;margin-top:30px'>FARM INTELLIGENCE WORKSPACE</div>"
            "<h1>Grow smarter. Plan with confidence.</h1>"
            "<p>Understand your plot, explore crop options and keep every farming decision in your hands.</p></div>"
            "<div style='color:#d7eee0;font-size:.85rem'>Plot intelligence · Crop planning · Farmer-led decisions</div></div>",
            unsafe_allow_html=True,
        )
    with right:
        st.markdown(
            "<div style='height:18px'></div><div class='small-label'>WELCOME TO AGROTRACE</div>"
            "<h2 style='margin:.4rem 0'>Your farm workspace awaits.</h2>"
            "<p style='color:#2c3530'>Sign in or create a local demo account.</p>",
            unsafe_allow_html=True,
        )
        tab1, tab2, tab3 = st.tabs(["Sign in", "Create account", "Admin Login"])

        with tab1:
            with st.form("login"):
                email = st.text_input("Email address", placeholder="you@example.com")
                password = st.text_input("Password", type="password")
                submit = st.form_submit_button("Sign in →", type="primary", use_container_width=True)

            if submit:
                user = storage.verify_user(email, password)
                if user:
                    st.session_state.user = user
                    st.session_state.admin_authenticated = False
                    clear_runtime_caches()
                    st.rerun()
                else:
                    st.error("Email or password is incorrect.")

        with tab2:
            with st.form("register"):
                name = st.text_input("Full name")
                email2 = st.text_input("Email address", key="register_email")
                p1 = st.text_input("Create password", type="password", key="register_password", help="At least 8 characters.")
                p2 = st.text_input("Confirm password", type="password", key="register_confirm")
                submit2 = st.form_submit_button("Create account →", type="primary", use_container_width=True)

            if submit2:
                if not name.strip() or not email2.strip() or not p1:
                    st.error("Complete all fields.")
                elif "@" not in email2 or "." not in email2.rsplit("@", 1)[-1]:
                    st.error("Enter a valid email address.")
                elif len(p1) < 8:
                    st.error("Password must contain at least 8 characters.")
                elif p1 != p2:
                    st.error("Passwords do not match.")
                else:
                    ok, msg = storage.create_user(name, email2, p1)
                    if ok:
                        st.success(msg + " Use the Sign in tab to continue.")
                    else:
                        st.error(msg)

        with tab3:
            st.subheader("Administrator Access")
            with st.form("admin_login"):
                admin_username = st.text_input("Admin username")
                admin_password = st.text_input("Admin password", type="password")
                admin_submit = st.form_submit_button("Access Admin Dashboard", type="primary", use_container_width=True)

            if admin_submit:
                try:
                    import hmac

                    config = st.secrets["admin"]
                    valid = hmac.compare_digest(admin_username, str(config["username"])) and hmac.compare_digest(
                        admin_password, str(config["password"])
                    )
                    if valid:
                        st.session_state.admin_authenticated = True
                        st.rerun()
                    else:
                        st.error("Invalid administrator credentials.")
                except Exception:
                    st.error("Admin configuration missing. Check .streamlit/secrets.toml.")

            st.caption(
                "Local prototype authentication. Use a unique demo password; "
                "production deployment needs managed authentication and HTTPS."
            )


# ---------- Admin Dashboard ----------
def admin_dashboard():
    st.title("🌱 AgroTrace AI — Admin Dashboard")
    st.caption("Private platform management")

    if st.button("↪ Sign out from Admin"):
        st.session_state.admin_authenticated = False
        st.rerun()

    stats = storage.get_admin_stats()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Registered Users", stats["users"])
    c2.metric("Total Farms", stats["farms"])
    c3.metric("Crop Plans", stats["plans"])
    c4.metric("Decisions", stats["decisions"])

    st.divider()
    st.subheader("👥 Registered Farmer Accounts")
    search = st.text_input("Search users", placeholder="Search by name or email")
    users = storage.get_all_users_admin(search)

    if users:
        df = pd.DataFrame(users).rename(
            columns={
                "id": "User ID",
                "name": "Full Name",
                "email": "Email",
                "created_at": "Registration Date",
                "farm_count": "Farms",
                "plan_count": "Crop Plans",
                "decision_count": "Decisions",
            }
        )
        st.dataframe(df, use_container_width=True, hide_index=True)
        csv = df.to_csv(index=False).encode("utf-8")
        st.download_button("Download User Report", data=csv, file_name="agrotrace_users.csv", mime="text/csv")
    else:
        st.info("No registered users found.")

    st.divider()
    st.metric("Active Farm Profiles", stats["active_farms"])


# ---------- Authentication Routing ----------
if "user" not in st.session_state:
    st.session_state.user = None

if "admin_authenticated" not in st.session_state:
    st.session_state.admin_authenticated = False

if not st.session_state.user:
    if st.session_state.admin_authenticated:
        admin_dashboard()
        st.stop()
    auth_view()
    st.stop()

user = st.session_state.user
uid = int(user["id"])

# ---------- User data bootstrap ----------
farms = get_user_farms(uid)
if not farms:
    preset = PLOT_PRESETS[0] if PLOT_PRESETS else {}
    soil = preset.get("regional_soil_index", {})
    storage.save_farm(
        uid,
        {
            "plot_id": preset.get("plot_id", "KA-HAS-01"),
            "label": preset.get("label", "Hassan Highland Plot"),
            "region": preset.get("region", "Hassan"),
            "lat": preset.get("lat"),
            "lon": preset.get("lon"),
            "area_acres": float(SAMPLE.get("constraints", {}).get("area_acres", 4.5)),
            "soil_ph": soil.get("ph"),
            "nitrogen": soil.get("nitrogen"),
            "phosphorus": soil.get("phosphorus"),
            "potassium": soil.get("potassium"),
            "notes": "Seeded from the supplied sample plot preset.",
        },
    )
    get_user_farms.clear()
    farms = get_user_farms(uid)

active = next((f for f in farms if f["is_active"]), farms[0])

if "farm_state_overrides" not in st.session_state:
    st.session_state.farm_state_overrides = {}

if "plan_values" not in st.session_state:
    sc = SAMPLE.get("constraints", {})
    st.session_state.plan_values = {
        "area": float(active.get("area_acres") or sc.get("area_acres", 4.5)),
        "budget": float(sc.get("budget_inr", 45000)),
        "water": sc.get("water_availability", "medium").title(),
        "season": sc.get("season", "Rabi"),
        "notes": "",
    }

if "force_market_refresh" not in st.session_state:
    st.session_state.force_market_refresh = False


@st.cache_data(ttl=300, show_spinner=False)
def run_live_analysis(plot_input_json: str, refresh_nonce: int = 0) -> dict:
    plot_input = json.loads(plot_input_json)
    return analyze_plot(plot_input, force_refresh=bool(refresh_nonce))


@st.cache_data(ttl=60, show_spinner=False)
def _fetch_ledger_population_cached(region: str, keys_tuple: tuple[str, ...]) -> dict[str, tuple[float, float, float]]:
    import sqlite3, pathlib
    from backend.step3_ledger import connect as connect_ledger

    pop_map: dict[str, tuple[float, float, float]] = {}
    if not keys_tuple:
        return pop_map

    tail = (region or "").split("-")[-1].strip().lower()

    def _read_db(con):
        con.row_factory = sqlite3.Row
        region_rows = con.execute(
            "SELECT crop, planted, capacity FROM ledger WHERE LOWER(region)=LOWER(?) OR LOWER(region) LIKE ?",
            (region, f"%{tail}%"),
        ).fetchall()
        global_rows = con.execute("SELECT crop, planted, capacity FROM ledger").fetchall()

        def _index(rows):
            idx = {}
            for r in rows:
                k = _norm_crop_key(r["crop"])
                cap = float(r["capacity"] or 0.0)
                if k and cap > 0 and k not in idx:
                    idx[k] = r
            return idx

        by_region = _index(region_rows)
        by_global = _index(global_rows)
        out = {}
        for key in keys_tuple:
            if not key:
                continue
            row = by_region.get(key) or by_global.get(key)
            if row is not None:
                planted = float(row["planted"] or 0.0)
                cap = float(row["capacity"])
                out[key] = (planted, cap, round((planted / cap) * 100.0, 1))
        return out

    con = None
    try:
        con = connect_ledger()
        pop_map = _read_db(con)
    except Exception as exc:
        print(f"[ledger_population] primary warning: {exc}")
    finally:
        if con is not None:
            con.close()

    fallback_path = pathlib.Path("data/regional_ledger.db")
    if fallback_path.exists():
        fcon = None
        try:
            fcon = sqlite3.connect(fallback_path)
            fb_map = _read_db(fcon)
            for key in keys_tuple:
                cur = pop_map.get(key)
                fb = fb_map.get(key)
                if fb and fb[0] > 0.0 and (cur is None or cur[0] == 0.0):
                    pop_map[key] = fb
        except Exception as exc:
            print(f"[ledger_population] fallback warning: {exc}")
        finally:
            if fcon is not None:
                fcon.close()

    return pop_map


def _fetch_ledger_population(region: str, crop_names: list[str]) -> dict[str, tuple[float, float, float]]:
    keys = tuple(dict.fromkeys(_norm_crop_key(n) for n in crop_names if _norm_crop_key(n)))
    return _fetch_ledger_population_cached(region, keys)


def build_live_state(
    active_farm: dict, plan_vals: dict, force_refresh: bool = False
) -> tuple[dict, list[dict], list[dict], bool, str]:
    """Run live Step 1-2 + Step 3 pipeline, falling back to sample data if needed."""
    resolved_state = (
        st.session_state.farm_state_overrides.get(active_farm["plot_id"])
        or _infer_state(active_farm)
    )
    plot_input = {
        "plot_id": active_farm["plot_id"],
        "state": resolved_state,
        "region": active_farm["region"],
        "area_acres": float(plan_vals["area"]),
        "water_availability": plan_vals["water"].lower(),
        "budget_inr": float(plan_vals["budget"]),
        "season": plan_vals["season"],
    }
    if active_farm.get("lat") is not None and active_farm.get("lon") is not None:
        plot_input["lat"] = float(active_farm["lat"])
        plot_input["lon"] = float(active_farm["lon"])

    soil_override = {
        k: float(active_farm[k])
        for k in ("soil_ph", "nitrogen", "phosphorus", "potassium")
        if active_farm.get(k) is not None
    }
    if soil_override:
        plot_input.update(soil_override)
        plot_input["soil_profile"] = {
            **soil_override,
            "ph": soil_override.get("soil_ph"),
            "source": "farmer_farm_profile",
        }

    try:
        nonce = 1 if force_refresh else 0
        analysis = run_live_analysis(json.dumps(plot_input, sort_keys=True), refresh_nonce=nonce)
        step1_2 = analysis.get("step1_2") or {}
        if "constraints" not in analysis and step1_2.get("constraints"):
            analysis = {**analysis, "constraints": step1_2["constraints"]}

        ranked = [
            dict(r)
            for r in (analysis.get("step3_ranked_crops") or analysis.get("ranked_crops") or [])
            if r.get("crop_name")
        ]
        for idx, r in enumerate(ranked, start=1):
            if r.get("rank") is None:
                r["rank"] = idx

        raw_candidates = [
            c
            for c in (
                analysis.get("all_ranked_crops")
                or analysis.get("candidate_crops")
                or step1_2.get("candidate_crops")
                or analysis.get("crops")
                or []
            )
            if c.get("crop_name")
        ]
        if not raw_candidates and ranked:
            raw_candidates = [dict(r) for r in ranked]

        all_names = [c["crop_name"] for c in raw_candidates] + [r["crop_name"] for r in ranked]
        pop_map = _fetch_ledger_population(analysis.get("region") or active_farm["region"], all_names)
        ranked_by_key = {_norm_crop_key(r["crop_name"]): r for r in ranked}
        seen_keys = set()
        merged: list[dict] = []

        for c in raw_candidates:
            cname = c["crop_name"]
            key = _norm_crop_key(cname)
            seen_keys.add(key)
            r_info = ranked_by_key.get(key, {})

            fit_val = _extract_fit_score(c, r_info)
            cost_val = c.get("estimated_cost_inr")
            if cost_val is None:
                cost_val = r_info.get("estimated_cost_inr", 0.0)

            yield_q = c.get("yield_range_quintals") or r_info.get("yield_range_quintals")
            yield_r = c.get("yield_range") or r_info.get("yield_range")
            real_flags = [
                f for f in ((c.get("risk_flags") or r_info.get("risk_flags")) or []) if f != "low_risk"
            ]
            if float(cost_val or 0.0) > float(plan_vals.get("budget") or 0.0) and "exceeds_budget" not in real_flags:
                real_flags.append("exceeds_budget")

            profit_val = r_info.get("expected_return_or_profit")
            if profit_val is None:
                profit_val = c.get("expected_return_or_profit")

            planted_ac, cap_ac, ledger_sat = pop_map.get(key, (None, None, None))
            sat_pct = r_info.get("saturation_pct")
            if sat_pct is None:
                sat_pct = c.get("saturation_pct")
            if sat_pct is None:
                sat_pct = ledger_sat

            sat_status = r_info.get("saturation_status") or c.get("saturation_status")
            if not sat_status and sat_pct is not None:
                sat_status = "high" if sat_pct >= 90 else ("moderate" if sat_pct >= 70 else "low")

            merged.append(
                {
                    **c,
                    **{k: v for k, v in r_info.items() if v is not None},
                    "fit_score": fit_val,
                    "estimated_cost_inr": float(cost_val or 0.0),
                    "yield_range_quintals": yield_q,
                    "yield_range": yield_r,
                    "risk_flags": real_flags,
                    "rank": r_info.get("rank", c.get("rank")),
                    "score": r_info.get("score", c.get("score")),
                    "expected_return_or_profit": profit_val,
                    "saturation_status": sat_status or "n/a",
                    "saturation_pct": sat_pct,
                    "current_acres": planted_ac,
                    "max_acres": cap_ac,
                    "why_ranked": r_info.get("why_ranked") or c.get("why_ranked", ""),
                }
            )

        for idx, r in enumerate(ranked, start=1):
            key = _norm_crop_key(r["crop_name"])
            if key not in seen_keys:
                planted_ac, cap_ac, ledger_sat = pop_map.get(key, (None, None, None))
                sat_pct = r.get("saturation_pct") if r.get("saturation_pct") is not None else ledger_sat
                merged.append(
                    {
                        **r,
                        "rank": r.get("rank") or idx,
                        "fit_score": _extract_fit_score(r),
                        "estimated_cost_inr": float(r.get("estimated_cost_inr") or 0.0),
                        "saturation_pct": sat_pct,
                        "saturation_status": r.get("saturation_status") or ("low" if sat_pct is not None else "n/a"),
                        "risk_flags": [f for f in (r.get("risk_flags") or []) if f != "low_risk"],
                        "current_acres": planted_ac,
                        "max_acres": cap_ac,
                    }
                )

        step2_fits = [float(m.get("fit_score") or 0.0) for m in merged]
        has_any_real_fit = any(v > 0.0 for v in step2_fits)
        total_pool = max(len(merged), 1)

        for idx, m in enumerate(merged):
            s3_fit = _extract_fit_score(
                {"fit_score": m.get("score") if (m.get("score") or 0) <= 1 else None}
            )
            cur_fit = float(m.get("fit_score") or 0.0)
            if cur_fit <= 0.0 and s3_fit > 0.0:
                cur_fit = s3_fit
            if cur_fit <= 0.0 and not has_any_real_fit:
                rank_pos = int(m.get("rank") or (idx + 1))
                cur_fit = round(max(0.25, 1.0 - ((rank_pos - 1) / total_pool) * 0.65), 3)
            m["fit_score"] = cur_fit

            if (
                m.get("current_acres") is None
                and m.get("max_acres") is None
                and m.get("saturation_pct") is None
            ):
                m["saturation_pct"] = 0.0
                if m.get("saturation_status") in (None, "", "n/a"):
                    m["saturation_status"] = "low"

        ranked_order = sorted(
            [m for m in merged if m.get("rank") is not None],
            key=lambda x: int(x["rank"]),
        )
        return analysis, merged, ranked_order or ranked, True, ""
    except Exception as exc:
        fallback = dict(SAMPLE)
        fallback["plot_id"] = active_farm["plot_id"]
        fallback["region"] = active_farm["region"]
        fallback["state"] = resolved_state
        fallback["constraints"] = {
            "area_acres": plan_vals["area"],
            "budget_inr": plan_vals["budget"],
            "water_availability": plan_vals["water"].lower(),
            "season": plan_vals["season"],
        }
        return fallback, SAMPLE_CROPS, [], False, str(exc)


PAGES = [
    "Overview",
    "My Farms",
    "Crop Planning",
    "Recommendations",
    "Crop Comparison",
    "Regional Insights",
    "Agnes AI",
    "Crop Growing Handbook",
    "Crop Assessment", "Mandi Cache",
    "Decision History",
    "Settings",
    "About",
]
ICONS = {
    "Overview": "⌂",
    "My Farms": "▦",
    "Crop Planning": "✳",
    "Recommendations": "✿",
    "Crop Comparison": "▥",
    "Regional Insights": "⌁",
    "Agnes AI": "✧",
    "Crop Growing Handbook": "🌱",
    "Crop Assessment": "??",
    "Mandi Cache": "??",
    "Decision History": "◷",
    "Settings": "⚙",
    "About": "ⓘ",
}
if "active_page" not in st.session_state:
    st.session_state.active_page = "Overview"
if "agnes_messages" not in st.session_state:
    st.session_state.agnes_messages = []

plan = st.session_state.plan_values
do_force = bool(st.session_state.force_market_refresh)
analysis, crops, ranked_crops, is_live, live_error = build_live_state(active, plan, force_refresh=do_force)
weather = analysis.get("weather_climate") or {}
region = analysis.get("region") or active["region"]
state_name = (
    st.session_state.farm_state_overrides.get(active["plot_id"])
    or (analysis.get("location") or {}).get("state")
    or analysis.get("state")
    or _infer_state(active)
)
plot_label = active["label"]
state_sig = (
    f"{active['plot_id']}|{state_name}|{region}|{plan['season']}|{plan['water']}|"
    f"{float(plan['area']):.2f}|{float(plan['budget']):.0f}"
)


# ---------- Sidebar ----------
with st.sidebar:
    st.markdown(
        "<div style='display:flex;align-items:center;gap:12px;margin-bottom:18px'>"
        "<div class='brand-mark'>🌱</div>"
        "<div><div style='font-weight:800;color:#111111;font-size:1.08rem'>AgroTrace AI</div>"
        "<div style='font-size:.68rem;color:#2c3530'>FARM INTELLIGENCE</div></div></div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<div class='profile-chip'>Signed in as<br><b>{user['name']}</b><br>"
        f"<span style='font-size:.72rem'>{user['email']}</span></div>",
        unsafe_allow_html=True,
    )
    if st.button("↪ Sign out", use_container_width=True):
        st.session_state.user = None
        st.rerun()
    st.markdown("<div class='small-label' style='margin:18px 0 8px'>WORKSPACE</div>", unsafe_allow_html=True)
    selected = st.radio(
        "Navigation",
        PAGES,
        index=PAGES.index(st.session_state.active_page),
        format_func=lambda x: f"{ICONS[x]}   {x}",
        label_visibility="collapsed",
    )
    st.session_state.active_page = selected
    st.divider()
    st.markdown("<div class='small-label'>ACTIVE FARM</div>", unsafe_allow_html=True)
    st.write(f"**{plot_label}**")
    st.caption(f"{region}, {state_name}")

    if is_live:
        st.markdown("<span class='status-live'>● LIVE PIPELINE & WEATHER</span>", unsafe_allow_html=True)
        if weather:
            soil_m = weather.get("soil_moisture_top_pct")
            et0 = weather.get("et0_mm_day")
            extra_ground = f" · Soil {soil_m}% · ET₀ {et0} mm/d" if soil_m is not None else ""
            st.caption(
                f"Avg {weather.get('avg_temp_c', '—')}°C · Max {weather.get('max_temp_7d_c', '—')}°C · "
                f"7d rain {weather.get('forecast_rain_mm', '—')} mm{extra_ground}"
            )
    else:
        st.markdown("<span class='status-sample'>● FALLBACK SAMPLE DATA</span>", unsafe_allow_html=True)
        st.caption(f"Live fallback active: {live_error}")

    if st.button("↻ Force refresh live data", key="sidebar_force_refresh", use_container_width=True):
        st.session_state.force_market_refresh = True
        clear_runtime_caches()
        st.rerun()

    probe_crop = ranked_crops[0]["crop_name"] if ranked_crops else "Onion"
    sample_price = _fetch_sidebar_probe_price(probe_crop, state=state_name, refresh_nonce=1 if do_force else 0)
    st.session_state.force_market_refresh = False

    stale_tag = " · STALE" if sample_price.get("is_stale") else ""
    arrival_tag = f" ({sample_price['arrival_date']})" if sample_price.get("arrival_date") else ""
    st.caption(
        f"Weather: {weather.get('source', 'Open-Meteo')} · "
        f"Mandi: {sample_price['source']}{arrival_tag}{stale_tag} · "
        f"Ledger: {'Supabase Synced' if supabase_sync_enabled() else 'Local SQLite'}"
    )

page = st.session_state.active_page


def header(kicker: str, title: str, subtitle: str):
    st.markdown(
        f"<div class='hero'><div class='eyebrow'>{kicker}</div><h1>{title}</h1><p>{subtitle}</p></div>",
        unsafe_allow_html=True,
    )


def section(title: str, sub: str = ""):
    st.markdown(
        f"<div style='margin:22px 0 10px'><h3 style='margin:0'>{title}</h3>"
        f"<div style='color:#2c3530;font-size:.82rem'>{sub}</div></div>",
        unsafe_allow_html=True,
    )


def fig_style(fig, height: int = 390, rotate_labels: bool = False):
    fig.update_layout(
        template="plotly_white",
        height=height,
        margin=dict(l=24, r=24, t=72, b=135 if rotate_labels else 52),
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font=dict(family="DM Sans", color="#111111", size=12),
        title=dict(font=dict(color="#111111", size=15)),
        legend=dict(orientation="h", y=1.14, x=0, font=dict(color="#111111")),
        showlegend=False,
    )
    fig.update_xaxes(
        showgrid=False,
        zeroline=False,
        tickangle=-40 if rotate_labels else 0,
        automargin=True,
        tickfont=dict(color="#111111", size=11),
        title_font=dict(color="#111111"),
    )
    fig.update_yaxes(
        showgrid=True,
        gridcolor="#e3e8e2",
        zeroline=False,
        tickfont=dict(color="#111111"),
        title_font=dict(color="#111111"),
    )
    return fig


CROP_DF_COLS = [
    "Crop",
    "Rank",
    "Fit score (%)",
    "Live Price (₹/q)",
    "Estimated cost (₹)",
    "Est. profit (₹)",
    "Saturation (%)",
    "Crop population",
    "Expected yield (quintals)",
    "Risk flags",
]


def crop_df(include_unranked: bool = True) -> pd.DataFrame:
    if not crops:
        return pd.DataFrame(columns=CROP_DF_COLS)
    rows = []
    for c in crops:
        rank_raw = c.get("rank")
        if not include_unranked and rank_raw is None and float(c.get("fit_score", 0)) <= 0.0:
            continue
        yr = c.get("yield_range_quintals") or {}
        expected_q = yr.get("expected")
        if expected_q is None and isinstance(c.get("yield_range"), (list, tuple)) and len(c["yield_range"]) >= 2:
            expected_q = round((sum(c["yield_range"]) / 2.0) * float(plan["area"]), 1)

        est_cost = int(c.get("estimated_cost_inr") or 0)
        live_price = float(c.get("live_price_per_quintal_inr") or c.get("price_per_quintal_inr") or 0.0)
        profit_raw = c.get("expected_return_or_profit")
        if profit_raw is None:
            profit_raw = c.get("expected_net_profit_inr")
        if profit_raw is None and expected_q is not None and live_price > 0:
            profit_raw = round((live_price * float(expected_q)) - est_cost)

        planted = c.get("current_acres")
        cap = c.get("max_acres")
        pop_cell = (
            f"{float(planted):,.0f} / {float(cap):,.0f} ac"
            if planted is not None and cap is not None
            else (f"{float(planted):,.0f} ac" if planted is not None else "—")
        )
        rows.append(
            {
                "Crop": c["crop_name"],
                "Rank": rank_raw if rank_raw is not None else "—",
                "Fit score (%)": round(float(c.get("fit_score", 0)) * 100, 1),
                "Live Price (₹/q)": int(live_price),
                "Estimated cost (₹)": est_cost,
                "Est. profit (₹)": int(profit_raw or 0),
                "Saturation (%)": c.get("saturation_pct") if c.get("saturation_pct") is not None else 0.0,
                "Crop population": pop_cell,
                "Expected yield (quintals)": expected_q,
                "Risk flags": ", ".join(c.get("risk_flags", [])) or "None",
            }
        )
    rows.sort(key=lambda r: (r["Rank"] == "—", int(r["Rank"]) if r["Rank"] != "—" else 9999, -r["Fit score (%)"]))
    return pd.DataFrame(rows, columns=CROP_DF_COLS)


@st.cache_data(ttl=600, show_spinner=False)
def _simulate_cached(sig: str, crop_name: str, analysis_json: str) -> dict | None:
    try:
        analysis_obj = json.loads(analysis_json)
        return simulate_crop(analysis_obj, crop_name)
    except Exception:
        return None


@st.cache_data(ttl=600, show_spinner=False)
def _explain_cached(sig: str, crop_name: str, crop_json: str, sim_json: str, analysis_json: str) -> dict:
    crop_obj = json.loads(crop_json)
    sim_obj = json.loads(sim_json) if sim_json else None
    analysis_obj = json.loads(analysis_json)
    try:
        res = explain_crop(analysis_obj, crop_obj, sim_obj, use_llm=True)
        if isinstance(res, dict) and "summary_reason" in res:
            return {
                "title": f"{res.get('crop_name', crop_name)} ({res.get('confidence_label', 'Prototype Fit')})",
                "positives": [res["summary_reason"], *(res.get("agronomic_tips") or [])],
                "cautions": [res["market_warning"]] if res.get("market_warning") else [],
                "disclaimer": f"Source: {res.get('source', 'agnes_ai')} · Prototype fit model on agronomic profiles.",
                "simulation": sim_obj,
            }
    except TypeError:
        pass

    fallback_exp = explain_crop(crop_obj, {"constraints": analysis_obj.get("constraints", {}), "simulation": sim_obj})
    fallback_exp["simulation"] = sim_obj
    return fallback_exp


def get_crop_explanation(crop: dict) -> dict:
    light_analysis = {
        "plot_id": analysis.get("plot_id"),
        "state": state_name,
        "region": region,
        "constraints": analysis.get("constraints") or {},
        "weather_climate": weather,
        "step2_payload": analysis.get("step2_payload") or {},
    }
    a_json = json.dumps(light_analysis, default=str, sort_keys=True)
    sim = _simulate_cached(state_sig, crop["crop_name"], a_json)
    c_json = json.dumps(crop, default=str, sort_keys=True)
    s_json = json.dumps(sim, default=str, sort_keys=True) if sim else ""
    return _explain_cached(state_sig, crop["crop_name"], c_json, s_json, a_json)


def render_final_verdict(section_key: str) -> None:
    verdict = build_final_verdict(crops, ranked_crops, plan, region, state=state_name, weather=weather)
    section("Final Verdict & Action Plan", "Conflict-checked summary for your plot, budget, and local market")

    v_best = verdict["what_should_be_grown"]
    v_can = verdict["what_can_be_grown"]
    v_done = verdict["what_can_be_done"]
    v_tips = verdict["other_suggestions"]

    c_a, c_b = st.columns(2)
    with c_a:
        with st.container(border=True):
            st.markdown("#### 1. What SHOULD be grown (Best Overall Pick)")
            if v_best:
                sat_label = f"{v_best['saturation_pct']:.1f}%" if v_best.get("saturation_pct") is not None else "Low / Open"
                bundle_note = (
                    f" (~₹{v_best['bundle_price_inr']:.0f}/bundle)"
                    if v_best.get("bundle_price_inr")
                    else ""
                )
                st.success(
                    f"**{v_best['crop_name']}** — Fit **{float(v_best.get('fit_score', 0))*100:.0f}%**, "
                    f"Est. profit **{_fmt_inr_compact(v_best.get('expected_return_or_profit'))}**, "
                    f"Regional saturation **{sat_label}**."
                )
                st.caption(
                    f"Est. cost ₹{float(v_best.get('estimated_cost_inr', 0)):,.0f} vs. ₹{float(plan['budget']):,.0f} budget · "
                    f"Rate ₹{float(v_best.get('live_price_per_quintal_inr') or 0):,.0f}/q{bundle_note} "
                    f"[{v_best.get('price_source', 'live')}]."
                )
            else:
                st.warning("No single crop fits your current budget/area without risk—adjust inputs in Crop Planning.")

    with c_b:
        with st.container(border=True):
            st.markdown("#### 2. What CAN be grown (Budget & Terrain Viable)")
            if v_can:
                for item in v_can:
                    sat_txt = f"{item['saturation_pct']:.0f}% sat" if item.get("saturation_pct") is not None else "open"
                    st.markdown(
                        f"- **{item['crop_name']}** — Fit {float(item.get('fit_score', 0))*100:.0f}% · "
                        f"Cost ₹{float(item.get('estimated_cost_inr', 0)):,.0f} · "
                        f"Profit {_fmt_inr_compact(item.get('expected_return_or_profit'))} ({sat_txt})"
                    )
            else:
                st.caption("Increase budget or reduce acreage to unlock viable alternatives.")

    c_c, c_d = st.columns(2)
    with c_c:
        with st.container(border=True):
            st.markdown("#### 3. What CAN be done with it (Sub-Products & Clash Check)")
            if v_done:
                sp_df = pd.DataFrame(v_done)[
                    ["subproduct", "shelf_life", "saturation_pct", "clash_status", "extra_profit_vs_raw"]
                ].rename(
                    columns={
                        "subproduct": "Sub-Product",
                        "shelf_life": "Shelf Life",
                        "saturation_pct": "Regional Used (%)",
                        "clash_status": "Clash Status",
                        "extra_profit_vs_raw": "Extra Gain vs Raw (₹)",
                    }
                )
                st.dataframe(sp_df, hide_index=True, use_container_width=True)
                for sp in v_done:
                    st.caption(f"• **{sp['subproduct']}**: {sp['notes']}")

                if v_best:
                    yr = v_best.get("yield_range_quintals") or {}
                    default_q = float(yr.get("expected") or 50.0)
                    chosen_sp = st.selectbox(
                        f"Reserve post-harvest pathway for {v_best['crop_name']} (prevents local clash)",
                        [sp["subproduct"] for sp in v_done],
                        key=f"reserve_sp_{section_key}",
                    )
                    if st.button("Lock sub-product in regional ledger", key=f"lock_sp_btn_{section_key}"):
                        res_sp = commit_subproduct_plan(
                            region, v_best["crop_name"], chosen_sp, default_q, state=state_name
                        )
                        st.success(
                            f"Reserved {default_q:.0f} q for **{res_sp['subproduct']}** in {region} "
                            f"(now {res_sp['saturation_pct']}% of regional capacity)."
                        )
                        st.rerun()
            else:
                st.caption("Select a crop to view post-harvest value-addition options.")

    with c_d:
        with st.container(border=True):
            st.markdown("#### 4. Other Suggestions & Risk Hedges")
            if v_tips:
                for tip in v_tips:
                    st.info(tip)
            else:
                st.caption("Conditions look balanced for your current plan.")


# ---------- Overview ----------
if page == "Overview":
    header(
        "FARMER WORKSPACE / OVERVIEW",
        f"Welcome back, {user['name'].split()[0]}.",
        "Live weather & soil moisture, mandi saturation, crop fit scores and profit simulations — in one place.",
    )
    if weather:
        flags_txt = ", ".join(weather.get("climate_flags") or []) or "No weather alerts"
        ground_txt = ""
        if weather.get("soil_moisture_top_pct") is not None:
            ground_txt = f" · Soil moisture {weather['soil_moisture_top_pct']}% · ET₀ {weather.get('et0_mm_day', '—')} mm/d"
        st.caption(
            f"LIVE WEATHER ({region}, {state_name}) · Avg temp {weather.get('avg_temp_c', '—')}°C · "
            f"7-day max {weather.get('max_temp_7d_c', '—')}°C · Forecast rain {weather.get('forecast_rain_mm', '—')} mm{ground_txt} · {flags_txt}"
        )

    a, b, c = st.columns(3)
    with a:
        st.metric("Selected farm", plot_label, f"{region}, {state_name}")
    with b:
        st.metric("Growing season", plan["season"], f"Water: {plan['water']}")
    with c:
        top_pick = ranked_crops[0]["crop_name"] if ranked_crops else "—"
        top_profit = (
            f"Est. profit {_fmt_inr_compact(ranked_crops[0].get('expected_return_or_profit'))}"
            if ranked_crops
            else "No ranked pick"
        )
        st.metric("Top ranked crop", top_pick, top_profit)

    a, b, c, d = st.columns(4)
    with a:
        st.metric("Cultivable area", f"{plan['area']:g} acres")
    with b:
        st.metric("Available budget", _fmt_inr_compact(plan["budget"]))
    with c:
        st.metric("Evaluated candidates", len(crops), f"{len(ranked_crops)} ranked")
    with d:
        soil_ph = (analysis.get("soil_profile") or {}).get("ph") or active.get("soil_ph")
        st.metric("Soil pH", f"{float(soil_ph):.1f}" if soil_ph is not None else "Not supplied")

    render_final_verdict("overview")

    section("Your farm at a glance", "Plot location and live Step 3 ranked shortlist")
    left, right = st.columns([1.2, 1])
    with left:
        coords = analysis.get("coordinates") or {}
        lat_val = active.get("lat") if active.get("lat") is not None else coords.get("lat")
        lon_val = active.get("lon") if active.get("lon") is not None else coords.get("lon")
        if lat_val is not None and lon_val is not None:
            mapdf = pd.DataFrame([{"Farm": plot_label, "Latitude": lat_val, "Longitude": lon_val, "Region": f"{region}, {state_name}"}])
            fig = px.scatter_mapbox(
                mapdf, lat="Latitude", lon="Longitude", hover_name="Farm", hover_data=["Region"], zoom=9, height=340
            )
            fig.update_layout(mapbox_style="open-street-map", margin=dict(l=0, r=0, t=0, b=0))
            st.plotly_chart(fig, use_container_width=True)
            st.caption("Map pin uses plot coordinates. Fit scores combine live weather/soil signals with agronomic profiles.")
        else:
            st.info("Coordinates have not been supplied for this plot.")
    with right:
        st.markdown("**Ranked crop shortlist**")
        display_list = (
            ranked_crops if ranked_crops else sorted(crops, key=lambda x: float(x.get("fit_score", 0)), reverse=True)[:3]
        )
        if display_list:
            for item in display_list:
                profit_val = item.get("expected_return_or_profit")
                headline = (
                    _fmt_inr_compact(profit_val)
                    if profit_val is not None
                    else f"{float(item.get('fit_score', 0)) * 100:.0f}%"
                )
                sub_txt = item.get("why_ranked") or f"Relative fit {float(item.get('fit_score', 0)) * 100:.0f}%"
                st.markdown(
                    f"<div class='crop-tile' style='margin-bottom:9px'>"
                    f"<b>#{item.get('rank', '—')} {item['crop_name']}</b>"
                    f"<div style='font-size:1.35rem;color:#176443;font-weight:800'>{headline}</div>"
                    f"<span class='muted'>{sub_txt}</span></div>",
                    unsafe_allow_html=True,
                )
        else:
            st.info("No crops fit the current budget and area. Increase budget or reduce acreage in Crop Planning.")

    section("Planning snapshot")
    df = crop_df(include_unranked=False)
    if not df.empty:
        chart_df = df.head(8).copy()
        rotate_snap = len(chart_df) > 5
        c1, c2 = st.columns(2)
        with c1:
            fig_fit = px.bar(chart_df, x="Crop", y="Fit score (%)", color="Crop", text="Fit score (%)")
            fig_fit.update_traces(texttemplate="%{text:.0f}%", textposition="outside", textfont_color="#111111", cliponaxis=False)
            st.plotly_chart(fig_style(fig_fit, 390, rotate_labels=rotate_snap), use_container_width=True)
        with c2:
            y_col = "Est. profit (₹)" if ranked_crops else "Estimated cost (₹)"
            chart_df["MoneyLabel"] = chart_df[y_col].apply(_fmt_inr_compact)
            fig_money = px.bar(chart_df, x="Crop", y=y_col, color="Crop", text="MoneyLabel")
            fig_money.update_traces(textposition="outside", textfont_color="#111111", cliponaxis=False)
            st.plotly_chart(fig_style(fig_money, 390, rotate_labels=rotate_snap), use_container_width=True)
    else:
        st.info("No candidate crops to chart for the current budget and acreage.")


# ---------- My Farms ----------
elif page == "My Farms":
    header("FARM MANAGEMENT", "My farms & plots", "Add, select and maintain your Pan-India farm records.")
    st.write(f"**{len(farms)} saved plot(s)**")
    for farm in farms:
        farm_state = st.session_state.farm_state_overrides.get(farm["plot_id"]) or _infer_state(farm)
        with st.container(border=True):
            x, y, z = st.columns([3, 1, 1])
            with x:
                st.markdown(f"**{farm['label']}**  {'🟢 Active' if farm['is_active'] else ''}")
                st.caption(f"{farm['plot_id']} · {farm['region']}, {farm_state} · {farm['area_acres']:g} acres")
                st.caption(
                    f"Coordinates: {farm['lat'] if farm['lat'] is not None else '—'}, "
                    f"{farm['lon'] if farm['lon'] is not None else '—'} · Soil pH: {farm['soil_ph'] if farm['soil_ph'] is not None else '—'}"
                )
            with y:
                if not farm["is_active"] and st.button("Set active", key=f"active_{farm['id']}"):
                    storage.set_active_farm(uid, farm["id"])
                    clear_runtime_caches()
                    st.rerun()
            with z:
                if st.button("Delete", key=f"delete_{farm['id']}", disabled=len(farms) == 1):
                    storage.delete_farm(uid, farm["id"])
                    clear_runtime_caches()
                    st.rerun()

    section("Add a farm plot", "Use a supplied preset or select Custom plot for any state and district across India.")
    preset_names = [p.get("label", p.get("plot_id")) for p in PLOT_PRESETS]
    preset_choice = st.selectbox("Start from a supplied preset", ["Custom plot"] + preset_names, key="add_farm_preset")
    is_custom_plot = preset_choice == "Custom plot"
    preset = {} if is_custom_plot else next((p for p in PLOT_PRESETS if p.get("label") == preset_choice), {})
    psoil = preset.get("regional_soil_index", {})
    default_state = "Karnataka" if is_custom_plot else _infer_state(preset)
    default_state_idx = INDIAN_STATES.index(default_state) if default_state in INDIAN_STATES else 10

    with st.form("add_farm", clear_on_submit=True):
        col1, col2 = st.columns(2)
        label = col1.text_input(
            "Plot name",
            value="" if is_custom_plot else preset.get("label", ""),
            placeholder="e.g., Nashik Onion & Grape Plot",
        )
        plotid = col2.text_input(
            "Plot ID",
            value="" if is_custom_plot else preset.get("plot_id", ""),
            placeholder="e.g., MH-NSK-01",
        )
        col1, col2, col3 = st.columns(3)
        state_in = col1.selectbox("State (Pan-India)", INDIAN_STATES, index=default_state_idx)
        region_in = col2.text_input(
            "District / Region",
            value="" if is_custom_plot else preset.get("region", ""),
            placeholder="e.g., Nashik, Warangal, Ludhiana, Davangere",
        )
        area_in = col3.number_input(
            "Area (acres)",
            min_value=0.1,
            max_value=100000.0,
            value=float(SAMPLE.get("constraints", {}).get("area_acres", 4.5)),
            step=0.1,
        )
        col1, col2 = st.columns(2)
        lat = col1.number_input("Latitude", value=float(preset.get("lat") or 0), format="%.6f")
        lon = col2.number_input("Longitude", value=float(preset.get("lon") or 0), format="%.6f")
        col1, col2, col3, col4 = st.columns(4)
        ph = col1.number_input("Soil pH", min_value=0.0, max_value=14.0, value=float(psoil.get("ph") or 0), step=0.1)
        nitrogen = col2.number_input("Nitrogen", min_value=0.0, max_value=10000.0, value=float(psoil.get("nitrogen") or 0), step=1.0)
        phosphorus = col3.number_input(
            "Phosphorus", min_value=0.0, max_value=10000.0, value=float(psoil.get("phosphorus") or 0), step=1.0
        )
        potassium = col4.number_input("Potassium", min_value=0.0, max_value=10000.0, value=float(psoil.get("potassium") or 0), step=1.0)
        notes = st.text_area("Field notes", placeholder="Optional observations; avoid entering sensitive personal information.")
        save = st.form_submit_button("Save plot", type="primary", use_container_width=True)
    if save:
        if not label.strip() or not plotid.strip() or not region_in.strip():
            st.error("Plot name, plot ID and district/region are required.")
        else:
            clean_pid = plotid.strip()
            st.session_state.farm_state_overrides[clean_pid] = state_in
            farm_payload = {
                "plot_id": clean_pid,
                "label": label.strip(),
                "region": region_in.strip(),
                "state": state_in,
                "lat": lat or None,
                "lon": lon or None,
                "area_acres": area_in,
                "soil_ph": ph or None,
                "nitrogen": nitrogen or None,
                "phosphorus": phosphorus or None,
                "potassium": potassium or None,
                "notes": notes,
            }
            try:
                storage.save_farm(uid, farm_payload)
            except TypeError:
                farm_payload.pop("state", None)
                storage.save_farm(uid, farm_payload)
            clear_runtime_caches()
            st.success(f"Farm saved ({region_in.strip()}, {state_in}) and set as active.")
            st.rerun()


# ---------- Crop Planning ----------
elif page == "Crop Planning":
    header(
        "PLAN YOUR SEASON",
        "Crop planning workspace",
        "Update plot constraints to recalculate weather, fit scores and regional ledger profit.",
    )
    st.info("Saving planning inputs immediately updates live Step 1–2 agronomic fit and Step 3 ledger rankings across all pages.")
    season_options = ["Kharif", "Rabi", "Summer", "Zaid"]
    cur_season = plan["season"] if plan["season"] in season_options else "Rabi"
    with st.form("planning_form"):
        labels = {f["label"]: f for f in farms}
        selected_label = st.selectbox(
            "Farm plot", list(labels), index=next((i for i, f in enumerate(farms) if f["is_active"]), 0)
        )
        col1, col2 = st.columns(2)
        area = col1.number_input(
            "Cultivable area (acres)", min_value=0.1, max_value=100000.0, value=float(plan["area"]), step=0.1
        )
        budget = col2.number_input(
            "Available budget (₹)", min_value=0.0, max_value=1_000_000_000.0, value=float(plan["budget"]), step=1000.0
        )
        col1, col2 = st.columns(2)
        water = col1.selectbox("Water availability", ["Low", "Medium", "High"], index=["Low", "Medium", "High"].index(plan["water"]))
        season = col2.selectbox("Growing season", season_options, index=season_options.index(cur_season))
        notes = st.text_area(
            "Additional field notes",
            value=plan.get("notes", ""),
            placeholder="Optional notes about irrigation, field conditions or constraints.",
        )
        submitted = st.form_submit_button("Save & recalculate", type="primary", use_container_width=True)
    if submitted:
        if area <= 0:
            st.error("Area must be greater than zero.")
        elif budget < 0:
            st.error("Budget cannot be negative.")
        else:
            chosen = labels[selected_label]
            storage.set_active_farm(uid, chosen["id"])
            st.session_state.plan_values = {
                "area": area,
                "budget": budget,
                "water": water,
                "season": season,
                "notes": notes,
            }
            storage.save_plan(uid, chosen["id"], area, budget, water, season, notes)
            clear_runtime_caches()
            st.success("Planning inputs saved and pipeline recalculated.")
            st.rerun()


    # ---------- Live farm weather dashboard ----------
    section("LIVE FARM WEATHER", f"Weather forecast for {plot_label}")

    daily_forecast = weather.get("daily_forecast") or []

    if weather.get("source") == "open-meteo_live" and daily_forecast:
        st.caption(
            "Live Open-Meteo forecast for the selected farm coordinates. "
            "Weather conditions may change as new forecasts are published."
        )

        m1, m2, m3, m4 = st.columns(4)
        current_temp = weather.get("current_temp_c")
        humidity = weather.get("current_humidity_pct")
        wind_speed = weather.get("current_wind_kmh")
        rain_total = weather.get("forecast_rain_mm")

        m1.metric(
            "Current temperature",
            f"{float(current_temp):.1f} °C" if current_temp is not None else "—",
        )
        m2.metric(
            "Humidity",
            f"{float(humidity):.0f}%" if humidity is not None else "—",
        )
        m3.metric(
            "Current wind",
            f"{float(wind_speed):.1f} km/h" if wind_speed is not None else "—",
        )
        m4.metric(
            "7-day rainfall",
            f"{float(rain_total):.1f} mm" if rain_total is not None else "—",
        )

        forecast_df = pd.DataFrame(daily_forecast)

        if not forecast_df.empty:
            forecast_df["date"] = pd.to_datetime(
                forecast_df["date"], errors="coerce"
            ).dt.strftime("%a %d %b")

            st.markdown("#### 7-day temperature forecast")
            temp_columns = [
                column for column in ("temp_max_c", "temp_min_c")
                if column in forecast_df.columns
            ]
            if temp_columns:
                temp_chart = forecast_df.set_index("date")[temp_columns].rename(
                    columns={
                        "temp_max_c": "Maximum temperature (°C)",
                        "temp_min_c": "Minimum temperature (°C)",
                    }
                )
                st.line_chart(temp_chart, use_container_width=True)

            st.markdown("#### Daily rainfall forecast")
            if "rain_mm" in forecast_df.columns:
                rain_chart = forecast_df.set_index("date")[["rain_mm"]].rename(
                    columns={"rain_mm": "Rainfall (mm)"}
                )
                st.bar_chart(rain_chart, use_container_width=True)

            display_columns = {
                "date": "Date",
                "temp_max_c": "Max temp (°C)",
                "temp_min_c": "Min temp (°C)",
                "rain_mm": "Rain (mm)",
                "rain_probability_pct": "Rain probability (%)",
                "wind_max_kmh": "Max wind (km/h)",
            }
            available_columns = [
                col for col in display_columns if col in forecast_df.columns
            ]
            st.dataframe(
                forecast_df[available_columns].rename(columns=display_columns),
                hide_index=True,
                use_container_width=True,
            )

        flags = weather.get("climate_flags") or []
        st.markdown("#### Agnes weather alerts")
        if flags:
            for flag in flags:
                message = flag.replace("_", " ").capitalize()
                st.warning(message)
        else:
            st.success("No major heat, heavy-rain or dry-spell flags detected by the current basic checks.")

        ground1, ground2, ground3 = st.columns(3)
        soil_top = weather.get("soil_moisture_top_pct")
        soil_root = weather.get("soil_moisture_root_pct")
        et0 = weather.get("et0_mm_day")

        ground1.metric(
            "Topsoil moisture",
            f"{float(soil_top):.1f}%" if soil_top is not None else "Not available",
        )
        ground2.metric(
            "Root-zone moisture",
            f"{float(soil_root):.1f}%" if soil_root is not None else "Not available",
        )
        ground3.metric(
            "FAO ET₀",
            f"{float(et0):.2f} mm/day" if et0 is not None else "Not available",
        )

        st.caption("Weather source: Open-Meteo. Soil moisture and ET₀ are modelled estimates, not direct field sensor measurements.")
    else:
        st.warning(
            "Live daily weather forecast is currently unavailable for this farm. "
            "Check that the farm has valid latitude and longitude, then use "
            "'Force refresh live data' in the sidebar."
        )

    section("Planning history", "Your most recent saved planning inputs")
    plans = storage.get_plans(uid, 10)
    if plans:
        st.dataframe(
            pd.DataFrame(plans)[
                ["created_at", "plot_label", "area_acres", "budget_inr", "water_availability", "season", "notes"]
            ],
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.caption("No saved plans yet. Save the form above to create your first planning record.")


# ---------- Recommendations ----------
elif page == "Recommendations":
    header(
        "CROP INTELLIGENCE",
        "Ranked crop recommendations",
        "Live Step 1–2 fit scores combined with Step 3 regional saturation, profit & Agnes AI explanations.",
    )
    render_final_verdict("recommendations")

    col1, col2 = st.columns([2, 1])
    query = col1.text_input("Search crops", placeholder="Search by crop name (e.g., Palak, Coriander, Onion)")
    min_score = col2.slider("Minimum relative fit (%)", 0, 100, 0)
    visible = [
        c
        for c in crops
        if query.lower() in c.get("crop_name", "").lower() and float(c.get("fit_score", 0)) * 100 >= min_score
    ]
    order = st.selectbox(
        "Sort candidates",
        ["Step 3 overall rank", "Highest fit score", "Highest est. profit", "Lowest estimated cost"],
    )
    if order == "Step 3 overall rank":
        visible = sorted(visible, key=lambda x: (x.get("rank") is None, x.get("rank") or 999))
    elif order == "Highest fit score":
        visible = sorted(visible, key=lambda x: x.get("fit_score", 0), reverse=True)
    elif order == "Highest est. profit":
        visible = sorted(visible, key=lambda x: x.get("expected_return_or_profit") or -1e9, reverse=True)
    else:
        visible = sorted(visible, key=lambda x: x.get("estimated_cost_inr", float("inf")))

    if not visible:
        st.warning(
            f"No candidate crops match right now (Current plan: {plan['area']:g} acres, budget ₹{plan['budget']:,.0f}, "
            f"water {plan['water']}, season {plan['season']}). Increase budget or lower acreage in Crop Planning."
        )

    sort_slug = _norm_crop_key(order)
    for start in range(0, len(visible), 2):
        cols = st.columns(2)
        for col_idx, (col, crop) in enumerate(zip(cols, visible[start : start + 2])):
            crop_key = _norm_crop_key(crop.get("crop_name")) or f"idx{start + col_idx}"
            y = crop.get("yield_range_quintals") or {}
            y_low = y.get("low")
            y_high = y.get("high")
            if (y_low is None or y_high is None) and isinstance(crop.get("yield_range"), (list, tuple)) and len(
                crop["yield_range"]
            ) >= 2:
                y_low = round(float(crop["yield_range"][0]) * float(plan["area"]), 1)
                y_high = round(float(crop["yield_range"][1]) * float(plan["area"]), 1)
            yield_disp = f"{y_low}–{y_high} q" if (y_low is not None and y_high is not None) else "—"

            planted = crop.get("current_acres")
            cap = crop.get("max_acres")
            pop_disp = (
                f"{float(planted):,.0f} / {float(cap):,.0f} ac"
                if planted is not None and cap is not None
                else (f"{float(planted):,.0f} ac" if planted is not None else "—")
            )

            with col:
                with st.container(border=True):
                    rank_val = crop.get("rank")
                    rank_badge = f"Rank #{rank_val} · " if rank_val is not None else "Unranked · "
                    st.subheader(f"{rank_badge}{crop['crop_name']}")
                    m1, m2, m3 = st.columns(3)
                    m1.metric("Relative fit", f"{float(crop.get('fit_score', 0)) * 100:.0f}%")
                    m2.metric("Est. profit", _fmt_inr_compact(crop.get("expected_return_or_profit")))
                    sat_raw = crop.get("saturation_pct")
                    sat_disp = f"{float(sat_raw):.1f}%" if sat_raw is not None else "—"
                    m3.metric("Saturation", sat_disp)

                    sat_status = str(crop.get("saturation_status") or "n/a").lower()
                    bundle_txt = f" (~₹{crop['bundle_price_inr']:.0f}/bundle)" if crop.get("bundle_price_inr") else ""
                    st.caption(
                        f"Status: {sat_status} · "
                        f"Mandi: ₹{float(crop.get('live_price_per_quintal_inr') or 0):,.0f}/q{bundle_txt} [{crop.get('price_source', 'live')}] · "
                        f"Est. cost: ₹{float(crop.get('estimated_cost_inr', 0)):,.0f} · "
                        f"Yield: {yield_disp} · "
                        f"Planted: {pop_disp}"
                    )
                    why = str(crop.get("why_ranked") or "").strip()
                    if why and "fit 0%" not in why.lower() and "fallback rank" not in why.lower():
                        st.caption(why)

                    with st.expander("Why is this crop recommended? (Agnes AI + What-If)"):
                        explanation = get_crop_explanation(crop)
                        for item in explanation["positives"]:
                            st.success(item)
                        for item in explanation["cautions"]:
                            st.warning(item)
                        sim = explanation.get("simulation")
                        if sim and sim.get("scenarios"):
                            st.markdown(f"**Oversupply stress test** (Break-even price: **₹{sim['break_even_price']}/quintal**)")
                            st.dataframe(pd.DataFrame(sim["scenarios"]), hide_index=True, use_container_width=True)
                        st.caption(explanation["disclaimer"])

                    if st.button(
                        "Ask Agnes about this crop",
                        key=f"agnes_{sort_slug}_{start}_{col_idx}_{crop_key}",
                    ):
                        q_text = f"Explain {crop['crop_name']} for my current plan."
                        st.session_state.agnes_messages.append({"role": "user", "content": q_text})
                        st.session_state.active_page = "Agnes AI"
                        st.rerun()


    # ---------- AI Crop Rotation & Soil Recovery Planner ----------
    st.divider()
    st.subheader("🌾 AI Crop Rotation & Soil Recovery Planner")
    st.write(
        "Review recent planting history and build a three-season rotation "
        "plan using the complete Agnes crop catalogue."
    )

    rotation_options = ["Not entered"] + [
        item["crop_name"]
        for item in HANDBOOK_CROPS
        if item.get("crop_name")
    ]

    history_cols = st.columns(3)
    history_labels = [
        "Crop planted 3 seasons ago",
        "Crop planted 2 seasons ago",
        "Most recently planted crop",
    ]
    history_values = []

    for idx, col in enumerate(history_cols):
        with col:
            value = st.selectbox(
                history_labels[idx],
                rotation_options,
                key=f"agnes_rotation_history_{idx}",
            )
            if value != "Not entered":
                history_values.append(value)

    if st.button(
        "🌱 Build my 3-season rotation plan",
        key="agnes_build_rotation_plan",
        type="primary",
    ):
        if not history_values:
            st.warning("Enter at least one previous crop to build a rotation plan.")
            st.session_state.pop("agnes_rotation_result", None)
        else:
            soil_data = analysis.get("soil_profile") or {
                "ph": active.get("soil_ph"),
                "nitrogen": active.get("nitrogen"),
                "phosphorus": active.get("phosphorus"),
                "potassium": active.get("potassium"),
            }
            st.session_state["agnes_rotation_result"] = analyze_crop_rotation(
                crop_history=history_values,
                soil_profile=soil_data,
                current_season=plan.get("season", "Rabi"),
            )

    rotation_result = st.session_state.get("agnes_rotation_result")

    if rotation_result:
        st.markdown("#### Your rotation analysis")

        repeated = rotation_result.get("repeated_recent_crops") or []
        if repeated:
            st.warning(
                "Repeated crops detected in your entered history: "
                + ", ".join(dict.fromkeys(repeated))
            )
        else:
            st.success("No repeated crop identities detected in the entered history.")

        st.caption(
            f"Catalogue entries considered: {rotation_result['catalogue_entries']} · "
            f"Unique crop identities after alias normalization: "
            f"{rotation_result['unique_rotation_candidates']}"
        )

        if rotation_result.get("plans"):
            st.markdown("#### Suggested next three seasons")
            plan_rows = [
                {
                    "Season": item["season"],
                    "Suggested crop": item["recommended_crop"],
                    "Crop group": item["crop_group"],
                    "Confidence": item["confidence"],
                    "Reason": " ".join(item["reasons"]),
                }
                for item in rotation_result["plans"]
            ]
            st.dataframe(
                pd.DataFrame(plan_rows),
                hide_index=True,
                use_container_width=True,
            )

            with st.expander("See alternative crops for each season"):
                for item in rotation_result["plans"]:
                    st.markdown(f"**{item['season']} alternatives**")
                    alternatives = item.get("alternatives") or []
                    if alternatives:
                        st.dataframe(
                            pd.DataFrame([
                                {
                                    "Crop": alt["crop_name"],
                                    "Crop group": alt["category"],
                                    "Reason": " ".join(alt["reasons"]),
                                }
                                for alt in alternatives
                            ]),
                            hide_index=True,
                            use_container_width=True,
                        )
                    else:
                        st.caption("No alternatives available.")

        st.markdown("#### Soil information")
        soil_values = rotation_result.get("soil_measurements_available") or {}
        if soil_values:
            st.write(soil_values)
        else:
            st.info("No soil-test measurements are currently available for this farm.")

        st.info(rotation_result["nutrient_diagnosis"])
        st.caption(rotation_result["method_note"])

    # ---------- Explore the complete Agnes crop catalogue ----------
    st.divider()
    st.subheader("🌱 Explore All 63 Crops")
    st.write(
        "Discover crops available in the Agnes AI Farmer Handbook. "
        "These handbook entries are separate from the numerically evaluated "
        "recommendations above."
    )

    catalog_col1, catalog_col2 = st.columns([2, 1])

    catalog_query = catalog_col1.text_input(
        "Search the complete crop catalogue",
        placeholder="Example: Wheat, Tomato, Coffee...",
        key="handbook_catalog_search",
    )

    catalog_categories = sorted({
        item.get("category", "Other")
        for item in HANDBOOK_CROPS
    })

    selected_category = catalog_col2.selectbox(
        "Filter by crop group",
        ["All groups"] + catalog_categories,
        key="handbook_catalog_category",
    )

    filtered_catalog = [
        item for item in HANDBOOK_CROPS
        if catalog_query.casefold() in item.get("crop_name", "").casefold()
        and (
            selected_category == "All groups"
            or item.get("category", "Other") == selected_category
        )
    ]

    st.caption(
        f"Showing {len(filtered_catalog)} of {len(HANDBOOK_CROPS)} handbook entries."
    )

    if filtered_catalog:
        st.dataframe(
            pd.DataFrame([
                {
                    "Crop": item["crop_name"],
                    "Crop group": item.get("category", "Other"),
                    "Availability": "Agnes handbook available",
                }
                for item in filtered_catalog
            ]),
            hide_index=True,
            use_container_width=True,
        )

        selected_handbook_crop = st.selectbox(
            "Choose a crop to explore in Agnes",
            [item["crop_name"] for item in filtered_catalog],
            key="recommendation_handbook_crop",
        )

        if st.button(
            "🌿 Explore this crop in Agnes Handbook",
            key="open_selected_handbook_crop",
            type="primary",
        ):
            st.session_state["agnes_selected_crop"] = selected_handbook_crop
            st.session_state["active_page"] = "Crop Growing Handbook"
            st.rerun()
    else:
        st.info("No crops match your search. Try another name or crop group.")


# ---------- Crop Comparison ----------
elif page == "Crop Comparison":
    header(
        "COMPARE OPTIONS",
        "Crop comparison studio",
        "Compare live fit scores, expected profit, saturation and oversupply stress scenarios.",
    )
    show_unranked = st.checkbox("Include unranked / over-budget crops", value=False)
    df = crop_df(include_unranked=show_unranked)
    if not df.empty:
        all_names = df["Crop"].tolist()
        ranked_names = [c["crop_name"] for c in ranked_crops if c.get("crop_name") in all_names]
        default_names = (ranked_names or all_names)[:8]

        selected_crops = st.multiselect(
            "Crops to compare (keep ≤ 10 for readable labels)",
            all_names,
            default=default_names,
        )
        metric = st.selectbox(
            "Chart metric",
            ["Est. profit (₹)", "Fit score (%)", "Live Price (₹/q)", "Estimated cost (₹)", "Saturation (%)", "Expected yield (quintals)"],
        )
        if selected_crops:
            comp = df[df["Crop"].isin(selected_crops)].copy()
            rotate = len(selected_crops) > 6
            fig = px.bar(comp, x="Crop", y=metric, color="Crop", text_auto=True)
            fig.update_traces(textposition="outside", textfont_color="#111111", cliponaxis=False)
            st.plotly_chart(fig_style(fig, height=440 if rotate else 390, rotate_labels=rotate), use_container_width=True)
            st.dataframe(comp, hide_index=True, use_container_width=True)
        else:
            st.info("Select at least one crop above to view comparison charts and metrics.")
    else:
        st.warning("No candidate crops available for comparison under the current budget and acreage. Adjust them in Crop Planning.")


# ---------- Regional Insights ----------
elif page == "Regional Insights":
    header(
        "REGIONAL INTELLIGENCE",
        "Regional supply & oversupply simulator",
        "Explore regional mandi saturation and test what happens if neighboring farms plant the same crop.",
    )
    st.metric("Selected region", f"{region}, {state_name}")

    ledger_rows = []
    for c in crops:
        planted = c.get("current_acres")
        cap = c.get("max_acres")
        ledger_rows.append(
            {
                "Crop": c["crop_name"],
                "Planted acres": f"{float(planted):,.0f}" if planted is not None else "—",
                "Capacity (acres)": f"{float(cap):,.0f}" if cap is not None else "—",
                "Saturation (%)": round(float(c["saturation_pct"]), 1) if c.get("saturation_pct") is not None else 0.0,
                "Status": str(c.get("saturation_status", "low")).title(),
            }
        )
    if ledger_rows:
        st.subheader("Regional crop population (planted acreage vs. capacity)")
        st.dataframe(pd.DataFrame(ledger_rows), hide_index=True, use_container_width=True)

    if ranked_crops:
        sim_crop_name = st.selectbox(
            "Select ranked crop to simulate regional oversupply", [c["crop_name"] for c in ranked_crops]
        )
        light_analysis = {
            "plot_id": analysis.get("plot_id"),
            "state": state_name,
            "region": region,
            "constraints": analysis.get("constraints") or {},
            "step3_ranked_crops": ranked_crops,
            "step2_payload": analysis.get("step2_payload") or {},
        }
        sim = _simulate_cached(state_sig, sim_crop_name, json.dumps(light_analysis, default=str, sort_keys=True))
        if sim:
            st.metric("Break-even mandi price", f"₹{sim['break_even_price']}/quintal")
            sim_df = pd.DataFrame(sim["scenarios"])
            st.plotly_chart(
                fig_style(
                    px.line(
                        sim_df,
                        x="extra_acres",
                        y="profit",
                        markers=True,
                        title=f"Projected profit vs. extra regional acres ({sim_crop_name})",
                    ),
                    340,
                ),
                use_container_width=True,
            )
            st.dataframe(sim_df, hide_index=True, use_container_width=True)
        else:
            st.info("Simulation unavailable for this crop.")
    else:
        st.info("Increase budget or adjust area in Crop Planning to see ranked regional simulations.")


# ---------- Agnes AI ----------
elif page == "Agnes AI":
    header(
        "AGNES AI",
        "Understand the trade-offs",
        "Ask questions about your live ranked crops, sub-products, budget, weather risks and regional saturation.",
    )

    def answer_agnes_question(user_q: str) -> str:
        q = user_q.lower()
        crop = next((c for c in crops if c["crop_name"].lower() in q), None)
        if crop:
            light_analysis = {
                "plot_id": analysis.get("plot_id"),
                "state": state_name,
                "region": region,
                "constraints": analysis.get("constraints") or {},
                "step3_ranked_crops": ranked_crops,
                "step2_payload": analysis.get("step2_payload") or {},
            }
            sim = _simulate_cached(
                state_sig,
                crop["crop_name"],
                json.dumps(light_analysis, default=str, sort_keys=True),
            )
            return build_agnes_full_playbook(
                crop, plan, region, state=state_name, weather=weather, simulation=sim
            )

        if any(k in q for k in ["sub-product", "subproduct", "process", "value", "after harvest", "what can be done"]):
            target = ranked_crops[0] if ranked_crops else (crops[0] if crops else None)
            if target:
                return build_agnes_full_playbook(target, plan, region, state=state_name, weather=weather)

        if any(k in q for k in ["budget", "cost", "afford"]):
            if not crops:
                return f"Your budget is **₹{plan['budget']:,.0f}** across **{plan['area']:g} acres**, which is currently too tight for candidate crop costs."
            return f"Your budget is **₹{plan['budget']:,.0f}**. Candidate costs: " + "; ".join(
                f"{c['crop_name']}: ₹{float(c.get('estimated_cost_inr', 0)):,.0f}" for c in crops[:8]
            )

        if "weather" in q or "rain" in q or "temp" in q or "soil" in q:
            return (
                f"Live weather & ground signals for **{region}, {state_name}**: avg temp **{weather.get('avg_temp_c', '—')}°C**, "
                f"7-day max **{weather.get('max_temp_7d_c', '—')}°C**, forecast rain **{weather.get('forecast_rain_mm', '—')} mm**, "
                f"topsoil moisture **{weather.get('soil_moisture_top_pct', '—')}%**, ET₀ **{weather.get('et0_mm_day', '—')} mm/day**. "
                f"Flags: {', '.join(weather.get('climate_flags') or []) or 'None'}."
            )

        if ranked_crops:
            top = ranked_crops[0]
            top_crop_obj = next((c for c in crops if c["crop_name"].lower() == top["crop_name"].lower()), top)
            playbook = build_agnes_full_playbook(top_crop_obj, plan, region, state=state_name, weather=weather)
            other_opts = "\n".join(
                f"- **#{r['rank']} {r['crop_name']}** (Est. profit {_fmt_inr_compact(r.get('expected_return_or_profit'))})"
                for r in ranked_crops[1:4]
            )
            if other_opts:
                return f"{playbook}\n\n#### Other Viable Alternatives\n{other_opts}"
            return playbook

        return "No crops fit within your current budget. Try increasing your budget in **Crop Planning**."

    if st.session_state.agnes_messages and st.session_state.agnes_messages[-1].get("role") == "user":
        last_user_q = st.session_state.agnes_messages[-1]["content"]
        st.session_state.agnes_messages.append({"role": "assistant", "content": answer_agnes_question(last_user_q)})

    left, right = st.columns([1.7, 1])
    with left:
        if not st.session_state.agnes_messages:
            st.markdown(
                "<div class='panel'><div class='panel-title'>Hello! I'm Agnes.</div>"
                "<p class='muted'>Ask me what crop you should grow, what sub-products to make after harvest, or how weather and budget affect your plot.</p></div>",
                unsafe_allow_html=True,
            )
        for msg in st.session_state.agnes_messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
        prompt = st.chat_input("Ask Agnes about crops, sub-products, profit, saturation, weather or budget…")
        if prompt:
            st.session_state.agnes_messages.append({"role": "user", "content": prompt})
            st.session_state.agnes_messages.append({"role": "assistant", "content": answer_agnes_question(prompt)})
            st.rerun()
    with right:
        st.markdown("**Try asking**")
        sample_prompts = [
            "What crop should I grow?",
            "What can be done after harvest?",
            "Why did the top crop rank #1?",
            "How does live weather and soil moisture affect my plot?",
            "Is my budget enough?",
        ]
        if crops:
            sample_prompts.append(f"Explain {crops[0]['crop_name']}")
        for idx_p, p in enumerate(sample_prompts):
            if st.button(p, key=f"agnes_prompt_{idx_p}", use_container_width=True):
                st.session_state.agnes_messages.append({"role": "user", "content": p})
                st.session_state.agnes_messages.append({"role": "assistant", "content": answer_agnes_question(p)})
                st.session_state.active_page = "Agnes AI"
                st.rerun()
        if st.button("Clear conversation", key="agnes_clear_btn", use_container_width=True):
            st.session_state.agnes_messages = []
            st.rerun()


# ---------- Decision History ----------
elif page == "Decision History":
    header(
        "FARMER CONTROL",
        "Your decisions, your records",
        "Approve a crop to update the regional ledger or log a local decision note.",
    )
    with st.form("decision_form"):
        crop_options = [c["crop_name"] for c in crops] or ["Palak (Spinach)", "Coriander (Leaves)", "Onion", "Tomato"]
        crop_name = st.selectbox("Crop under consideration", crop_options)
        decision = st.radio("Your decision", ["Approved", "Rejected", "Needs review"], horizontal=True)
        note = st.text_area("Decision note (optional)", placeholder="Why are you making this decision? Add field observations.")
        save = st.form_submit_button("Save decision & update ledger", type="primary", use_container_width=True)
    if save:
        ledger_msg = ""
        ledger_status = "Not connected — local record only"
        if decision == "Approved":
            try:
                ledger_res = approve_crop(crop_name, active["plot_id"], region, float(plan["area"]))
                clear_runtime_caches()
                ledger_status = f"Committed ({ledger_res['saturation_pct']}% sat)"
                ledger_msg = f" Regional ledger updated ({ledger_res['saturation_pct']}% saturation in {region})."
            except Exception as exc:
                ledger_status = f"Error: {exc}"
                ledger_msg = f" Ledger note: {exc}"
        storage.save_decision(
            uid, active["id"], plot_label, region, crop_name, float(plan["area"]), decision, note, ledger_status=ledger_status
        )
        st.success(f"Decision saved to your history.{ledger_msg}")
        st.rerun()

    decisions = storage.get_decisions(uid)
    section("Decision history", f"{len(decisions)} saved record(s), scoped to your account")
    if decisions:
        dfdec = pd.DataFrame(decisions)
        st.dataframe(
            dfdec[["created_at", "plot_label", "crop_name", "area_acres", "decision", "note", "ledger_status"]],
            hide_index=True,
            use_container_width=True,
        )
        with st.expander("Delete a local decision record"):
            choice = st.selectbox(
                "Select record", decisions, format_func=lambda d: f"#{d['id']} · {d['crop_name']} · {d['decision']}"
            )
            if st.button("Delete selected record"):
                storage.delete_decision(uid, choice["id"])
                st.rerun()
    else:
        st.info("No decisions recorded yet. Approving a crop above updates both your history and the regional ledger.")


# ---------- Settings ----------
elif page == "Settings":
    header("ACCOUNT", "Workspace settings", "Review your account and local data controls.")
    st.markdown("<div class='panel'><div class='panel-title'>Account profile</div>", unsafe_allow_html=True)
    st.write("**Name:**", user["name"])
    st.write("**Email:**", user["email"])
    st.caption("Account data is stored in the local SQLite database on this computer.")
    st.markdown("</div>", unsafe_allow_html=True)
    section("Your workspace data")
    st.metric("Saved farm plots", len(get_user_farms(uid)))
    st.metric("Saved planning records", len(storage.get_plans(uid)))
    st.metric("Saved decisions", len(storage.get_decisions(uid)))


# ---------- Crop Assessment ----------
elif page == "Crop Assessment":
    _hist_analysis = locals().get("analysis") or st.session_state.get("analysis")
    _hist_crops = (
        locals().get("crops")
        or locals().get("merged")
        or locals().get("ranked_crops")
        or st.session_state.get("ranked_crops")
        or []
    )
    _hist_region = (
        locals().get("region")
        or (locals["plan_vals"].get("region") if "plan_vals" in locals() and isinstance(locals["plan_vals"], dict) else None)
        or "Davangere"
    )
    _hist_area = float(
        (locals["plan_vals"].get("area") if "plan_vals" in locals() and isinstance(locals["plan_vals"], dict) else None)
        or locals().get("area_acres")
        or 1.0
    )
    try:
        render_historical_assessment(
            analysis=_hist_analysis,
            crops=_hist_crops,
            region=_hist_region,
            area_acres=_hist_area,
        )
    except Exception as _hist_err:
        st.warning(f"Historical assessment could not render: {_hist_err}")

# ---------- Mandi Cache ----------
elif page == "Mandi Cache":
    header(
        "MARKET CACHE",
        "Supabase mandi_price_cache",
        "Read-only view of synced Agmarknet price snapshots (does not alter crop scoring).",
    )
    try:
        from backend.supabase_store import get_supabase_client

        sb = get_supabase_client()
        if sb is None:
            st.warning("Supabase credentials are not set in the environment (SUPABASE_URL and key).")
        else:
            res = (
                sb.table("mandi_price_cache")
                .select("state,commodity,market,arrival_date,modal_price_inr,source_status,fetched_at")
                .order("fetched_at", desc=True)
                .limit(200)
                .execute()
            )
            cache_rows = res.data or []
            if cache_rows:
                st.dataframe(pd.DataFrame(cache_rows), hide_index=True, use_container_width=True)
            else:
                st.info("No rows found in mandi_price_cache yet.")
    except Exception as exc:
        st.error(f"Could not load mandi_price_cache: {exc}")


# ---------- Crop Growing Handbook ----------
elif page == "Crop Growing Handbook":
    render_handbook()


# ---------- About ----------
else:
    header("ABOUT AGROTRACE", "Agriculture decisions, made clearer", "A farmer-first regional crop and supply co-pilot.")
    for title, body in [
        ("01 · Plot intelligence & live weather", "Combines plot coordinates and soil profile with live Open-Meteo 7-day weather, topsoil moisture, and FAO ET₀ signals."),
        ("02 · Agronomic fit & leafy catalog", "Scores vegetables, spices, and leafy greens (Palak, Methi, Coriander, Amaranth) against season, water, soil pH, and temperature."),
        ("03 · Regional supply & sub-product ledgers", "Tracks regional planted acreage and post-harvest sub-product capacity in SQLite with optional Supabase sync, penalizing crowded channels."),
        ("04 · Agnes AI explanations", "Explains ranked recommendations, break-even prices, sub-product clash checks, and weather/market risks in plain language."),
        ("05 · Farmer-in-the-loop approval", "Approving a crop records the farmer's decision and updates regional planted acreage live."),
    ]:
        with st.container(border=True):
            st.markdown(f"**{title}**")
            st.caption(body)

st.divider()
st.caption("AGROTRACE AI · FARMER-FIRST DECISION SUPPORT")
