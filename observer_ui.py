"""Standalone local-only UI for the recording observer; not the live dashboard."""
import io
import json

import pandas as pd
import streamlit as st

from pipeline.observer import ObserverConfig, make_demo_csv, read_recording, replay

st.set_page_config(page_title="SenseLayer Offline Observer", layout="wide")
st.title("SenseLayer – motor nélküli megfigyelő")
st.caption("Célhardver: 2WD robotautó · ESP32-S3/OV5640 · TB6612FNG. Ebben az appban nincs eszközkapcsolat vagy motorvezérlés.")
st.info("OFFLINE kutatási eszköz. Az ALPHA_RISE kísérleti jelváltozás, nem bizonyított szándék vagy megbízható szemállapot-detektálás.")
file = st.file_uploader("Muse-felvétel CSV (max. 32 MiB, 250 000 sor)", type=["csv"])
units = st.selectbox("A fájl mintáinak explicit mértékegysége", ["uV", "V"])
st.caption("Elvárt oszlopok: timestamp vagy timestamps (másodperc), TP9, AF7, AF8, TP10. 256 Hz, 2 s ablakok; az első 3 egymást követő jó ablak a kísérleti baseline.")


def analyze(text, kind, input_units):
    st.session_state.pop("observer_report", None)
    try:
        data = read_recording(io.StringIO(text), units=input_units)
        st.session_state["observer_report"] = replay(data, ObserverConfig(), source_kind=kind)
    except (ValueError, UnicodeError) as error:
        st.error(f"A felvétel nem elemezhető: {error}")


if st.button("Szintetikus működési példa", key="demo"):
    analyze(make_demo_csv(), "synthetic_fixture", "uV")
if st.button("Feltöltött felvétel elemzése", disabled=file is None):
    st.session_state.pop("observer_report", None)
    if file.size > 32 * 1024 * 1024:
        st.error("A felvétel nagyobb 32 MiB-nál.")
    else:
        try:
            analyze(file.getvalue().decode("utf-8-sig"), "unverified_recording", units)
        except UnicodeError:
            st.error("A CSV UTF-8 szöveg legyen.")

report = st.session_state.get("observer_report")
if report:
    if report["source_kind"] == "synthetic_fixture":
        st.warning("SYNTHETIC / SZINTETIKUS TESZTADAT – nem Muse-mérés, nem fiziológiai validáció.")
    else:
        st.warning("Feltöltött, függetlenül nem hitelesített felvétel. Az eredet és a kalibráció nincs validálva.")
    st.success("Motorvezérlés: TILTVA. Minden ablak motion_command értéke NONE.")
    rows = []
    for w in report["windows"]:
        rows.append({"time_seconds": w["start_seconds"], "state": w["state"],
                     "quality": w["quality"]["label"],
                     "alpha_ratio": w["features"]["alpha_ratio"] if w["features"] else None,
                     "baseline": w["baseline"], "threshold": w["threshold"],
                     "reasons": ", ".join(w["reasons"])})
    frame = pd.DataFrame(rows)
    st.line_chart(frame.set_index("time_seconds")[["alpha_ratio", "baseline", "threshold"]])
    st.dataframe(frame, hide_index=True)
    st.caption("BLOCKED: hibás/minőségi vagy időzítési ablak; az addigi baseline törlődik. Ezután ismét 3 egymást követő jó ablak kell. A visszajátszás ideje nem bizonyít élő forrásfrissességet.")
    st.download_button("JSON ablaknapló letöltése", json.dumps(report, indent=2, allow_nan=False),
                       file_name="observer-report.json", mime="application/json")
