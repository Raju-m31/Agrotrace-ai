"""AgroTrace AI — complete frontend prototype; backend engines intentionally remain unconnected."""
from __future__ import annotations
import json, sys
from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from frontend import storage
from frontend.agnes_explainer import explain_crop

st.set_page_config(page_title="AgroTrace AI | Farm Intelligence", page_icon="🌱", layout="wide", initial_sidebar_state="expanded")
DATA = ROOT / "data"

def read_json(name):
    with (DATA / name).open(encoding="utf-8") as f: return json.load(f)

PLOT_PRESETS = read_json("plots_and_soil_presets.json")
SAMPLE = read_json("sample_step2_output.json")
CROP_PROFILES = read_json("crop_profiles.json")
SAMPLE_CROPS = SAMPLE.get("candidate_crops", [])

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap');
:root{--forest:#176443;--deep:#123d2d;--mint:#eaf3e9;--ink:#20372b;--muted:#78877d;--line:#e5ece4}
html,body,[class*="css"]{font-family:'DM Sans',sans-serif}.stApp{background:#f4f6f2;color:var(--ink)}
.block-container{max-width:1500px;padding-top:1.5rem;padding-bottom:2rem}
[data-testid="stSidebar"]{background:#fbfcfa;border-right:1px solid var(--line)}[data-testid="stSidebar"]>div:first-child{padding-top:1.2rem}
[data-testid="stSidebar"] [data-testid="stRadio"]>label{display:none}[data-testid="stSidebar"] [role="radiogroup"]{gap:4px}
[data-testid="stSidebar"] [role="radiogroup"] label{padding:9px 11px;border-radius:11px;color:#53675a;border:1px solid transparent;font-weight:600}
[data-testid="stSidebar"] [role="radiogroup"] label:hover{background:#edf4ed;color:#175c3e}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked){background:#e8f2e9;color:#155b3d;border-color:#d5e7d7}
h1,h2,h3{font-family:'Manrope',sans-serif;color:#193c2c;letter-spacing:-.025em}h1{font-weight:800}
[data-testid="stMetric"]{background:#fff;border:1px solid var(--line);padding:16px 17px;border-radius:16px;box-shadow:0 3px 14px #1c392608}
[data-testid="stMetricLabel"]{color:#758278;font-weight:600}[data-testid="stMetricValue"]{color:#173f2d;font-family:'Manrope',sans-serif}
div.stButton>button,div.stFormSubmitButton>button{border-radius:11px;font-weight:700;min-height:2.65rem}
div.stButton>button[kind="primary"],div.stFormSubmitButton>button[kind="primary"]{background:#176443;border:1px solid #176443;color:white}
div.stButton>button[kind="primary"]:hover{background:#104b32;border-color:#104b32}
[data-testid="stPlotlyChart"]{background:#fff;border:1px solid #e7ede6;border-radius:15px;padding:6px}
[data-testid="stExpander"]{background:#fff;border:1px solid #e6ece5;border-radius:13px}
.hero{background:linear-gradient(115deg,#123d2d,#1b704b 62%,#3a9161);padding:27px 30px;border-radius:20px;color:white;margin-bottom:19px;box-shadow:0 10px 28px #144e311f;position:relative;overflow:hidden}
.hero h1{color:white;font-size:2rem;margin:0 0 7px}.hero p{color:#dceee1;margin:0;font-size:.97rem}.eyebrow{color:#b8ddc4;text-transform:uppercase;letter-spacing:.13em;font-size:.7rem;font-weight:800;margin-bottom:8px}
.panel{background:#fff;border:1px solid #e6ece5;border-radius:16px;padding:17px 18px;height:100%;box-shadow:0 3px 14px #1c392608}.panel-title{color:#234633;font-family:'Manrope';font-size:1rem;font-weight:800;margin-bottom:5px}.muted{color:#78857c;font-size:.82rem}
.brand-mark{background:linear-gradient(145deg,#21885a,#105137);width:43px;height:43px;display:flex;align-items:center;justify-content:center;border-radius:13px;color:white;font-size:1.4rem}
.profile-chip{background:#edf5ee;border:1px solid #dfebdf;border-radius:12px;padding:10px 12px;color:#315b42}
.auth-shell{background:white;border:1px solid #e3ebe2;border-radius:24px;padding:26px;box-shadow:0 24px 70px #14412a12}
.auth-hero{background:linear-gradient(145deg,#103d2b,#248458);border-radius:19px;padding:32px;color:white;min-height:430px;display:flex;flex-direction:column;justify-content:space-between}
.auth-hero h1{color:white;font-size:2.35rem;line-height:1.1}.auth-hero p{color:#dceee3}
.small-label{font-size:.7rem;letter-spacing:.12em;font-weight:800;color:#8fa398;text-transform:uppercase}
.status-sample{display:inline-block;background:#fff4dc;color:#79551b;border:1px solid #f1dfb8;border-radius:20px;padding:4px 9px;font-size:.72rem;font-weight:700}
.crop-tile{background:#fff;border:1px solid var(--line);border-radius:15px;padding:16px;height:100%}
footer{visibility:hidden}
@media(max-width:800px){.block-container{padding-left:1rem;padding-right:1rem}.hero{padding:22px}.hero h1{font-size:1.55rem}.auth-hero{min-height:260px}.auth-hero h1{font-size:1.8rem}}
</style>
""", unsafe_allow_html=True)

# ---------- Authentication ----------
def auth_view():
    left,right=st.columns([1.05,.95],gap="large")
    with left:
        st.markdown("<div class='auth-hero'><div><div style='font-size:1.8rem;font-weight:800'>🌱 AgroTrace AI</div><div class='small-label' style='color:#b8ddc4;margin-top:30px'>FARM INTELLIGENCE WORKSPACE</div><h1>Grow smarter. Plan with confidence.</h1><p>Understand your plot, explore crop options and keep every farming decision in your hands.</p></div><div style='color:#d7eee0;font-size:.85rem'>Plot intelligence · Crop planning · Farmer-led decisions</div></div>",unsafe_allow_html=True)
    with right:
        st.markdown("<div style='height:18px'></div><div class='small-label'>WELCOME TO AGROTRACE</div><h2 style='margin:.4rem 0'>Your farm workspace awaits.</h2><p style='color:#78877d'>Sign in or create a local demo account.</p>",unsafe_allow_html=True)
        tab1,tab2=st.tabs(["Sign in","Create account"])
        with tab1:
            with st.form("login"):
                email=st.text_input("Email address",placeholder="you@example.com")
                password=st.text_input("Password",type="password")
                submit=st.form_submit_button("Sign in →",type="primary",use_container_width=True)
            if submit:
                user=storage.verify_user(email,password)
                if user: st.session_state.user=user; st.rerun()
                else: st.error("Email or password is incorrect.")
        with tab2:
            with st.form("register"):
                name=st.text_input("Full name")
                email2=st.text_input("Email address",key="register_email")
                p1=st.text_input("Create password",type="password",key="register_password",help="At least 8 characters.")
                p2=st.text_input("Confirm password",type="password",key="register_confirm")
                submit2=st.form_submit_button("Create account →",type="primary",use_container_width=True)
            if submit2:
                if not name.strip() or not email2.strip() or not p1: st.error("Complete all fields.")
                elif "@" not in email2 or "." not in email2.rsplit("@",1)[-1]: st.error("Enter a valid email address.")
                elif len(p1)<8: st.error("Password must contain at least 8 characters.")
                elif p1!=p2: st.error("Passwords do not match.")
                else:
                    ok,msg=storage.create_user(name,email2,p1)
                    if ok: st.success(msg+" Use the Sign in tab to continue.")
                    else: st.error(msg)
        st.caption("Local prototype authentication. Use a unique demo password; production deployment needs managed authentication and HTTPS.")

if "user" not in st.session_state: st.session_state.user=None
if not st.session_state.user:
    auth_view(); st.stop()
user=st.session_state.user
uid=int(user["id"])

# ---------- User data bootstrap ----------
farms=storage.get_farms(uid)
if not farms:
    preset=PLOT_PRESETS[0] if PLOT_PRESETS else {}
    soil=preset.get("regional_soil_index",{})
    storage.save_farm(uid,{"plot_id":preset.get("plot_id","DEMO-01"),"label":preset.get("label","My sample farm"),"region":preset.get("region","Region not supplied"),"lat":preset.get("lat"),"lon":preset.get("lon"),"area_acres":float(SAMPLE.get("constraints",{}).get("area_acres",1)),"soil_ph":soil.get("ph"),"nitrogen":soil.get("nitrogen"),"phosphorus":soil.get("phosphorus"),"potassium":soil.get("potassium"),"notes":"Seeded from the supplied sample plot preset."})
farms=storage.get_farms(uid)
active=next((f for f in farms if f["is_active"]),farms[0])
if "plan_values" not in st.session_state:
    sc=SAMPLE.get("constraints",{})
    st.session_state.plan_values={"area":float(active.get("area_acres") or sc.get("area_acres",1)),"budget":float(sc.get("budget_inr",45000)),"water":sc.get("water_availability","medium").title(),"season":sc.get("season","Rabi"),"notes":""}

PAGES=["Overview","My Farms","Crop Planning","Recommendations","Crop Comparison","Regional Insights","Agnes AI","Decision History","Settings","About"]
ICONS={"Overview":"⌂","My Farms":"▦","Crop Planning":"✳","Recommendations":"✿","Crop Comparison":"▥","Regional Insights":"⌁","Agnes AI":"✧","Decision History":"◷","Settings":"⚙","About":"ⓘ"}
if "active_page" not in st.session_state: st.session_state.active_page="Overview"
if "agnes_messages" not in st.session_state: st.session_state.agnes_messages=[]

# active farm and current plan
farms=storage.get_farms(uid); active=next((f for f in farms if f["is_active"]),farms[0])
plan=st.session_state.plan_values
payload=dict(SAMPLE)
payload["plot_id"]=active["plot_id"]; payload["region"]=active["region"]
payload["coordinates"]={"lat":active["lat"],"lon":active["lon"]}
payload["constraints"]={"area_acres":plan["area"],"budget_inr":plan["budget"],"water_availability":plan["water"].lower(),"season":plan["season"]}
payload["soil_profile"]={"source":"saved plot preset / farmer record","ph":active["soil_ph"],"nitrogen":active["nitrogen"],"phosphorus":active["phosphorus"],"potassium":active["potassium"]}
crops=SAMPLE_CROPS
region=active["region"]; plot_label=active["label"]

# ---------- Sidebar ----------
with st.sidebar:
    st.markdown("<div style='display:flex;align-items:center;gap:12px;margin-bottom:18px'><div class='brand-mark'>🌱</div><div><div style='font-weight:800;color:#183e2d;font-size:1.08rem'>AgroTrace AI</div><div style='font-size:.68rem;color:#87948a'>FARM INTELLIGENCE</div></div></div>",unsafe_allow_html=True)
    st.markdown(f"<div class='profile-chip'>Signed in as<br><b>{user['name']}</b><br><span style='font-size:.72rem'>{user['email']}</span></div>",unsafe_allow_html=True)
    if st.button("↪ Sign out",use_container_width=True): st.session_state.user=None; st.rerun()
    st.markdown("<div class='small-label' style='margin:18px 0 8px'>WORKSPACE</div>",unsafe_allow_html=True)
    selected=st.radio("Navigation",PAGES,index=PAGES.index(st.session_state.active_page),format_func=lambda x:f"{ICONS[x]}   {x}",label_visibility="collapsed")
    st.session_state.active_page=selected
    st.divider(); st.markdown("<div class='small-label'>ACTIVE FARM</div>",unsafe_allow_html=True)
    st.write(f"**{plot_label}**"); st.caption(region)
    st.markdown("<span class='status-sample'>● SAMPLE ENGINE DATA</span>",unsafe_allow_html=True)
    st.caption("Raju's Step 1–2 and Sohan's Step 3 will be connected after frontend completion.")

page=st.session_state.active_page

def header(kicker,title,subtitle):
    st.markdown(f"<div class='hero'><div class='eyebrow'>{kicker}</div><h1>{title}</h1><p>{subtitle}</p></div>",unsafe_allow_html=True)
def section(title,sub=""):
    st.markdown(f"<div style='margin:22px 0 10px'><h3 style='margin:0'>{title}</h3><div style='color:#7a887e;font-size:.82rem'>{sub}</div></div>",unsafe_allow_html=True)
def fig_style(fig,height=320):
    fig.update_layout(height=height,margin=dict(l=12,r=12,t=35,b=12),paper_bgcolor="rgba(0,0,0,0)",plot_bgcolor="rgba(0,0,0,0)",font=dict(family="DM Sans",color="#617267"),legend=dict(orientation="h",y=1.12,x=0))
    fig.update_xaxes(showgrid=False,zeroline=False); fig.update_yaxes(showgrid=True,gridcolor="#edf1ec",zeroline=False)
    return fig

def crop_df():
    return pd.DataFrame([{"Crop":c["crop_name"],"Suitability estimate (%)":round(float(c.get("fit_score",0))*100,1),"Estimated cost (₹)":int(c.get("estimated_cost_inr",0)),"Expected yield (quintals)":(c.get("yield_range_quintals") or {}).get("expected"),"Risk flags":", ".join(c.get("risk_flags",[])) or "Not supplied"} for c in crops])

# ---------- Overview ----------
if page=="Overview":
    header("FARMER WORKSPACE / OVERVIEW",f"Welcome back, {user['name'].split()[0]}.","Your farm conditions, crop opportunities and planning details — together in one place.")
    st.caption("SAMPLE WORKSPACE · Figures below come from the checked-in demonstration dataset and your saved local inputs.")
    a,b,c=st.columns(3)
    with a: st.metric("Selected farm",plot_label,region)
    with b: st.metric("Growing season",plan["season"],"Current planning input")
    with c: st.metric("Water availability",plan["water"],"Farmer-provided input")
    a,b,c,d=st.columns(4)
    with a: st.metric("Cultivable area",f"{plan['area']:g} acres")
    with b: st.metric("Available budget",f"₹{plan['budget']:,.0f}")
    with c: st.metric("Crop opportunities",len(crops),"Sample candidates")
    with d: st.metric("Soil pH",f"{float(active['soil_ph']):.1f}" if active.get("soil_ph") is not None else "Not supplied")
    section("Your farm at a glance","Plot location and current demonstration crop shortlist")
    left,right=st.columns([1.2,1])
    with left:
        if active.get("lat") is not None and active.get("lon") is not None:
            mapdf=pd.DataFrame([{"Farm":plot_label,"Latitude":active["lat"],"Longitude":active["lon"],"Region":region}])
            fig=px.scatter_mapbox(mapdf,lat="Latitude",lon="Longitude",hover_name="Farm",hover_data=["Region"],zoom=9,height=340)
            fig.update_layout(mapbox_style="open-street-map",margin=dict(l=0,r=0,t=0,b=0))
            st.plotly_chart(fig,use_container_width=True)
            st.caption("Map pin uses the plot coordinates in the supplied preset. It is not a surveyed farm boundary.")
        else: st.info("Coordinates have not been supplied for this plot.")
    with right:
        st.markdown("**Crop shortlist**")
        for crop in sorted(crops,key=lambda x:float(x.get("fit_score",0)),reverse=True):
            st.markdown(f"<div class='crop-tile' style='margin-bottom:9px'><b>{crop['crop_name']}</b><div style='font-size:1.35rem;color:#176443;font-weight:800'>{float(crop.get('fit_score',0))*100:.0f}%</div><span class='muted'>Sample suitability estimate · Estimated cost ₹{float(crop.get('estimated_cost_inr',0)):,.0f}</span></div>",unsafe_allow_html=True)
    section("Planning snapshot")
    c1,c2=st.columns(2)
    with c1:
        st.plotly_chart(fig_style(px.bar(crop_df(),x="Crop",y="Suitability estimate (%)",color="Crop",text_auto=".0f"),300),use_container_width=True)
    with c2:
        st.plotly_chart(fig_style(px.bar(crop_df(),x="Crop",y="Estimated cost (₹)",color="Crop"),300),use_container_width=True)
    st.info("Changing planning inputs saves your plan but does not recalculate model suitability yet. That requires Raju's Step 1–2 engine.")

# ---------- My Farms ----------
elif page=="My Farms":
    header("FARM MANAGEMENT","My farms & plots","Add, select and maintain your local farm records.")
    farms=storage.get_farms(uid)
    st.write(f"**{len(farms)} saved plot(s)**")
    for farm in farms:
        with st.container(border=True):
            x,y,z=st.columns([3,1,1])
            with x:
                st.markdown(f"**{farm['label']}**  {'🟢 Active' if farm['is_active'] else ''}")
                st.caption(f"{farm['plot_id']} · {farm['region']} · {farm['area_acres']:g} acres")
                st.caption(f"Coordinates: {farm['lat'] if farm['lat'] is not None else '—'}, {farm['lon'] if farm['lon'] is not None else '—'} · Soil pH: {farm['soil_ph'] if farm['soil_ph'] is not None else '—'}")
            with y:
                if not farm["is_active"] and st.button("Set active",key=f"active_{farm['id']}"):
                    storage.set_active_farm(uid,farm["id"]); st.rerun()
            with z:
                if st.button("Delete",key=f"delete_{farm['id']}",disabled=len(farms)==1):
                    storage.delete_farm(uid,farm["id"]); st.rerun()
    section("Add a farm plot","Use the supplied preset or enter a farmer-managed plot. Boundary geometry is not available in this prototype.")
    with st.form("add_farm",clear_on_submit=True):
        preset_names=[p.get("label",p.get("plot_id")) for p in PLOT_PRESETS]
        preset_choice=st.selectbox("Start from a supplied preset",["Custom plot"]+preset_names)
        preset=next((p for p in PLOT_PRESETS if p.get("label")==preset_choice),{})
        psoil=preset.get("regional_soil_index",{})
        col1,col2=st.columns(2)
        label=col1.text_input("Plot name",value=preset.get("label", ""))
        plotid=col2.text_input("Plot ID",value=preset.get("plot_id", ""))
        region_in=col1.text_input("Region / district",value=preset.get("region", ""))
        area_in=col2.number_input("Area (acres)",min_value=.1,max_value=100000.0,value=float(SAMPLE.get("constraints",{}).get("area_acres",1)),step=.1)
        col1,col2=st.columns(2)
        lat=col1.number_input("Latitude",value=float(preset.get("lat") or 0),format="%.6f")
        lon=col2.number_input("Longitude",value=float(preset.get("lon") or 0),format="%.6f")
        col1,col2,col3,col4=st.columns(4)
        ph=col1.number_input("Soil pH",min_value=0.0,max_value=14.0,value=float(psoil.get("ph") or 0),step=.1)
        nitrogen=col2.number_input("Nitrogen",min_value=0.0,value=float(psoil.get("nitrogen") or 0),step=1.0)
        phosphorus=col3.number_input("Phosphorus",min_value=0.0,value=float(psoil.get("phosphorus") or 0),step=1.0)
        potassium=col4.number_input("Potassium",min_value=0.0,value=float(psoil.get("potassium") or 0),step=1.0)
        notes=st.text_area("Field notes",placeholder="Optional observations; avoid entering sensitive personal information.")
        save=st.form_submit_button("Save plot",type="primary",use_container_width=True)
    if save:
        if not label.strip() or not plotid.strip() or not region_in.strip(): st.error("Plot name, plot ID and region are required.")
        else:
            storage.save_farm(uid,{"plot_id":plotid.strip(),"label":label.strip(),"region":region_in.strip(),"lat":lat or None,"lon":lon or None,"area_acres":area_in,"soil_ph":ph or None,"nitrogen":nitrogen or None,"phosphorus":phosphorus or None,"potassium":potassium or None,"notes":notes})
            st.success("Farm saved and set as active."); st.rerun()
    if active.get("lat") is not None and active.get("lon") is not None:
        section("Active plot location")
        st.map(pd.DataFrame([{"lat":active["lat"],"lon":active["lon"]}]),zoom=9)

# ---------- Crop Planning ----------
elif page=="Crop Planning":
    header("PLAN YOUR SEASON","Crop planning workspace","Enter the constraints you want the crop engine to consider.")
    st.info("These values are saved as your planning inputs. Crop-fit scores remain sample values until the Step 1–2 engine is connected.")
    with st.form("planning_form"):
        farms=storage.get_farms(uid); labels={f["label"]:f for f in farms}
        selected_label=st.selectbox("Farm plot",list(labels),index=next((i for i,f in enumerate(farms) if f["is_active"]),0))
        col1,col2=st.columns(2)
        area=col1.number_input("Cultivable area (acres)",min_value=.1,max_value=100000.0,value=float(plan["area"]),step=.1)
        budget=col2.number_input("Available budget (₹)",min_value=0.0,max_value=1_000_000_000.0,value=float(plan["budget"]),step=1000.0)
        col1,col2=st.columns(2)
        water=col1.selectbox("Water availability",["Low","Medium","High"],index=["Low","Medium","High"].index(plan["water"]))
        season=col2.selectbox("Growing season",["Kharif","Rabi","Summer"],index=["Kharif","Rabi","Summer"].index(plan["season"]))
        notes=st.text_area("Additional field notes",value=plan.get("notes",""),placeholder="Optional notes about irrigation, field conditions or constraints.")
        submitted=st.form_submit_button("Save planning inputs",type="primary",use_container_width=True)
    if submitted:
        if area<=0: st.error("Area must be greater than zero.")
        elif budget<0: st.error("Budget cannot be negative.")
        else:
            chosen=labels[selected_label]; storage.set_active_farm(uid,chosen["id"])
            st.session_state.plan_values={"area":area,"budget":budget,"water":water,"season":season,"notes":notes}
            storage.save_plan(uid,chosen["id"],area,budget,water,season,notes)
            st.success("Your planning inputs have been saved to your local workspace."); st.rerun()
    section("Planning history","Your most recent saved planning inputs")
    plans=storage.get_plans(uid,10)
    if plans: st.dataframe(pd.DataFrame(plans)[["created_at","plot_label","area_acres","budget_inr","water_availability","season","notes"]],hide_index=True,use_container_width=True)
    else: st.caption("No saved plans yet. Save the form above to create your first planning record.")

# ---------- Recommendations ----------
elif page=="Recommendations":
    header("CROP INTELLIGENCE","Your crop shortlist","Review the candidate crops and understand the assumptions behind each estimate.")
    st.warning("DEMO DATA: These candidates and suitability values are from sample_step2_output.json, not recalculated for your latest inputs.")
    col1,col2=st.columns([2,1]); query=col1.text_input("Search crops",placeholder="Search by crop name")
    min_score=col2.slider("Minimum sample suitability",0,100,0)
    visible=[c for c in crops if query.lower() in c.get("crop_name","").lower() and float(c.get("fit_score",0))*100>=min_score]
    order=st.selectbox("Sort candidates",["Highest suitability","Lowest estimated cost","Highest expected yield"])
    if order=="Highest suitability": visible=sorted(visible,key=lambda x:x.get("fit_score",0),reverse=True)
    elif order=="Lowest estimated cost": visible=sorted(visible,key=lambda x:x.get("estimated_cost_inr",float("inf")))
    else: visible=sorted(visible,key=lambda x:(x.get("yield_range_quintals") or {}).get("expected",0),reverse=True)
    if not visible: st.info("No sample crops match those filters.")
    for start in range(0,len(visible),2):
        cols=st.columns(2)
        for col,crop in zip(cols,visible[start:start+2]):
            y=crop.get("yield_range_quintals") or {}
            with col:
                with st.container(border=True):
                    st.subheader(crop["crop_name"]); st.metric("Sample fit estimate",f"{float(crop.get('fit_score',0))*100:.0f}%")
                    x1,x2=st.columns(2); x1.metric("Estimated cost",f"₹{float(crop.get('estimated_cost_inr',0)):,.0f}"); x2.metric("Expected yield",f"{y.get('expected','—')} q")
                    st.caption(f"Yield range: {y.get('low','—')}–{y.get('high','—')} quintals · Risk flags: {', '.join(crop.get('risk_flags',[])) or 'Not supplied'}")
                    with st.expander("Why is this crop in the shortlist?"):
                        explanation=explain_crop(crop,{"constraints":payload["constraints"]})
                        for item in explanation["positives"]: st.success(item)
                        for item in explanation["cautions"]: st.warning(item)
                        st.caption(explanation["disclaimer"])
                    if st.button("Ask Agnes about this crop",key=f"agnes_{crop['crop_name']}"):
                        st.session_state.agnes_messages.append({"role":"user","content":f"Explain {crop['crop_name']} for my current plan."})
                        st.session_state.active_page="Agnes AI"; st.rerun()

# ---------- Crop Comparison ----------
elif page=="Crop Comparison":
    header("COMPARE OPTIONS","Crop comparison studio","Compare sample candidate costs, suitability estimates and yield ranges side by side.")
    st.warning("All figures are sample Step 2 values. They are not live predictions for your saved plan.")
    df=crop_df()
    if not df.empty:
        selected_crops=st.multiselect("Crops to compare",df["Crop"].tolist(),default=df["Crop"].tolist())
        comp=df[df["Crop"].isin(selected_crops)]
        metric=st.selectbox("Chart metric",["Suitability estimate (%)","Estimated cost (₹)","Expected yield (quintals)"])
        st.plotly_chart(fig_style(px.bar(comp,x="Crop",y=metric,color="Crop",text_auto=True),380),use_container_width=True)
        if len(comp):
            ydf=pd.DataFrame([{"Crop":c["crop_name"],"Low":(c.get("yield_range_quintals") or {}).get("low"),"Expected":(c.get("yield_range_quintals") or {}).get("expected"),"High":(c.get("yield_range_quintals") or {}).get("high")} for c in crops if c["crop_name"] in selected_crops])
            st.markdown("**Expected yield ranges (quintals)**")
            st.dataframe(ydf,hide_index=True,use_container_width=True)
            st.dataframe(comp,hide_index=True,use_container_width=True)
    else: st.info("No crop data is available for comparison.")

# ---------- Regional Insights ----------
elif page=="Regional Insights":
    header("REGIONAL INTELLIGENCE","Regional supply signals","Understand sowing patterns and mandi capacity when verified ledger data is available.")
    ledger=read_json("regional_ledger_seed.json")
    st.info("Regional ledger integration is intentionally deferred until Sohan's Step 3 module and seed schema are ready.")
    if ledger:
        st.json(ledger)
    else:
        st.markdown("<div class='panel'><div class='panel-title'>No regional ledger figures supplied</div><p class='muted'>Sowing ratios and mandi capacity will appear here after the Step 3 ledger is implemented. We will not manufacture regional statistics.</p></div>",unsafe_allow_html=True)
    st.metric("Selected region",region)
    st.caption("Current region is taken from the selected farm record. No mandi capacity or saturation score is inferred.")

# ---------- Agnes AI ----------
elif page=="Agnes AI":
    header("AGNES AI","Understand the trade-offs","Ask questions about the current sample crop shortlist, entered budget, water and risk notes.")
    st.warning("Agnes currently uses transparent rule-based responses grounded in the local sample data. It is not a connected LLM or an agronomist.")
    left,right=st.columns([1.7,1])
    with left:
        if not st.session_state.agnes_messages:
            st.markdown("<div class='panel'><div class='panel-title'>Hello! I'm Agnes.</div><p class='muted'>I can explain the sample crop shortlist, compare estimated costs with your budget and highlight supplied risk notes.</p></div>",unsafe_allow_html=True)
        for msg in st.session_state.agnes_messages:
            with st.chat_message(msg["role"]): st.markdown(msg["content"])
        prompt=st.chat_input("Ask Agnes about crops, budget, water or risks…")
        if prompt:
            st.session_state.agnes_messages.append({"role":"user","content":prompt})
            q=prompt.lower(); answer="I can explain crop suitability estimates, compare sample costs with your entered budget, discuss water availability or list supplied risk notes. Try asking about a crop by name."
            crop=next((c for c in crops if c["crop_name"].lower() in q),None)
            if crop:
                e=explain_crop(crop,{"constraints":payload["constraints"]})
                answer=f"### {e['title']}\n\n**What the sample says**\n"+"\n".join(f"- {x}" for x in e["positives"])+"\n\n**Things to check**\n"+"\n".join(f"- {x}" for x in e["cautions"])+f"\n\n_{e['disclaimer']}_"
            elif any(k in q for k in ["budget","cost","afford"]):
                answer=f"Your current entered budget is **₹{plan['budget']:,.0f}**. Sample estimated costs: "+"; ".join(f"{c['crop_name']}: ₹{float(c.get('estimated_cost_inr',0)):,.0f}" for c in crops)+". These are sample costs, not current supplier quotes."
            elif "water" in q or "irrigat" in q:
                answer=f"Your plan records water availability as **{plan['water']}**. Sample crop risk notes: "+"; ".join(f"{c['crop_name']}: {', '.join(c.get('risk_reasons',[])) or 'No risk note supplied'}" for c in crops)
            elif "highest" in q or "best" in q or "suitab" in q:
                best=max(crops,key=lambda c:float(c.get("fit_score",0)),default=None)
                answer=(f"The highest supplied sample fit estimate is **{best['crop_name']}** at {float(best.get('fit_score',0))*100:.0f}%. It is not a recalculated result for your current plan or a guarantee." if best else "No candidate data is available.")
            elif "risk" in q:
                answer="\n".join(f"- **{c['crop_name']}**: {', '.join(c.get('risk_reasons',[])) or 'No risk reason supplied'}" for c in crops)
            st.session_state.agnes_messages.append({"role":"assistant","content":answer}); st.rerun()
    with right:
        st.markdown("**Try asking**")
        for p in ["Which crop has the highest sample fit?","Is my budget enough?","What should I check about water?","Explain Tomato risks","Compare Ragi and French Beans"]:
            if st.button(p,use_container_width=True): st.session_state.agnes_messages.append({"role":"user","content":p}); st.session_state.active_page="Agnes AI"; st.rerun()
        if st.button("Clear conversation",use_container_width=True): st.session_state.agnes_messages=[]; st.rerun()

# ---------- Decision History ----------
elif page=="Decision History":
    header("FARMER CONTROL","Your decisions, your records","Record a local farmer decision and review it later. Ledger synchronization is pending.")
    with st.form("decision_form"):
        crop_name=st.selectbox("Crop under consideration",[c["crop_name"] for c in crops])
        decision=st.radio("Your decision",["Approved","Rejected","Needs review"],horizontal=True)
        note=st.text_area("Decision note (optional)",placeholder="Why are you making this decision? Add field observations.")
        save=st.form_submit_button("Save decision to my history",type="primary",use_container_width=True)
    if save:
        storage.save_decision(uid,active["id"],plot_label,region,crop_name,float(plan["area"]),decision,note)
        st.success("Decision saved to your local account history. It has not been sent to Sohan's regional ledger."); st.rerun()
    decisions=storage.get_decisions(uid)
    section("Decision history",f"{len(decisions)} saved record(s), scoped to your account")
    if decisions:
        dfdec=pd.DataFrame(decisions)
        st.dataframe(dfdec[["created_at","plot_label","crop_name","area_acres","decision","note","ledger_status"]],hide_index=True,use_container_width=True)
        with st.expander("Delete a local decision record"):
            choice=st.selectbox("Select record",decisions,format_func=lambda d:f"#{d['id']} · {d['crop_name']} · {d['decision']}")
            if st.button("Delete selected record"): storage.delete_decision(uid,choice["id"]); st.rerun()
    else: st.info("No decisions recorded yet. Your saved decisions will appear here across sessions on this device.")

# ---------- Settings ----------
elif page=="Settings":
    header("ACCOUNT","Workspace settings","Review your account and local data controls.")
    st.markdown("<div class='panel'><div class='panel-title'>Account profile</div>",unsafe_allow_html=True)
    st.write("**Name:**",user["name"]); st.write("**Email:**",user["email"]); st.caption("Account data is stored in the local SQLite database on this computer.")
    st.markdown("</div>",unsafe_allow_html=True)
    section("Your workspace data")
    st.metric("Saved farm plots",len(storage.get_farms(uid)))
    st.metric("Saved planning records",len(storage.get_plans(uid)))
    st.metric("Saved decisions",len(storage.get_decisions(uid)))
    st.warning("Do not share the SQLite database publicly. A production deployment needs per-user server-side authorization, backups, encryption at rest and privacy controls.")

# ---------- About ----------
else:
    header("ABOUT AGROTRACE","Agriculture decisions, made clearer","A farmer-first regional crop and supply co-pilot.")
    for title,body in [("01 · Plot intelligence","Capture plot identity, coordinates, soil information and farmer-entered constraints."),("02 · Crop planning","Record area, budget, water availability and season."),("03 · Crop and regional intelligence","Raju's Step 1–2 engine and Sohan's Step 3 ledger will provide live candidate scoring and regional supply signals after integration."),("04 · Agnes explanations","Explain the supplied crop fit, assumptions, missing information and risks transparently."),("05 · Farmer decision","The farmer reviews options and records an approval, rejection or request for review.")]:
        with st.container(border=True): st.markdown(f"**{title}**"); st.caption(body)
    st.info("This is a frontend prototype. Sample crop values are illustrative and must not be treated as agronomic, financial, weather or market guarantees.")

st.divider()
st.caption("AGROTRACE AI · FARMER-FIRST DECISION SUPPORT · FRONTEND PROTOTYPE · LOCAL DATA STORAGE")
