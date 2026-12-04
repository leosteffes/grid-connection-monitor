"""Seite 6: Datenqualität - Importprotokoll, Bereinigung, Namenszuordnung und Datenabdeckung."""
import pandas as pd
import streamlit as st

from src import charts, metrics
from src.context import get_context
from src.data_cleaning import field_labels
from src.exports import download_buttons
from src.ui import styled_table, empty_state, page_header, source_box
from src.utils import fmt_datetime, fmt_int, settings

ctx = get_context()
ds, f, win = ctx.ds, ctx.f, ctx.win
page_header("Datenqualität", "Transparenz über Import, Bereinigung, Zuordnung und Abdeckung der Daten", ctx)

# ---------------------------------------------------------------------------
# Importprotokoll
# ---------------------------------------------------------------------------
st.subheader("Importprotokoll")
cols = st.columns(2)
for col, key, report, missing in [(cols[0], "gfk", ds.gfk_report, ds.gfk_missing), (cols[1], "mastr", ds.mastr_report, ds.mastr_missing)]:
    meta = ds.meta.get(key, {})
    with col:
        st.markdown(f"**{meta.get('name', key)}**")
        st.caption(f"Letzter Import: {fmt_datetime(meta.get('loaded_at'))} · Verarbeitet: {fmt_datetime(meta.get('processed_at'))} · "
                   f"Importweg: {meta.get('import_path')} · Datei: {meta.get('filename')}")
        if missing:
            st.error("Datei nicht verwendbar: " + ", ".join(m.rstrip(".") for m in missing) + ". Bitte Spaltenzuordnung auf der Seite 'Daten-Import' prüfen.")
        st.dataframe(report.as_table(), hide_index=True, width="stretch")
        for note in report.notes:
            st.caption("ℹ️ " + note)

# ---------------------------------------------------------------------------
# Netzbetreiber-Zuordnung
# ---------------------------------------------------------------------------
st.subheader("Netzbetreiber-Zuordnung (Register → Netzanschlussdaten)")
nm = settings().get("name_matching", {})
st.caption(f"Automatische Zuordnung ab Score {nm.get('auto_threshold', 95)}; {nm.get('review_threshold', 85)}–"
           f"{nm.get('auto_threshold', 95) - 1} = Prüfbedarf (wird NICHT übernommen); darunter = nicht zugeordnet. "
           "Bestätigte Zuordnungen können in config/operator_aliases.csv ergänzt werden.")
matches = ds.matches.copy()
if matches.empty:
    empty_state("Keine Registerdaten mit Netzbetreiberangaben vorhanden.")
else:
    status_counts = matches["status"].value_counts()
    units_by_status = matches.groupby("status")["n_units"].sum()
    k = st.columns(4)
    k[0].metric("Automatisch zugeordnete Namen", fmt_int(status_counts.get("automatisch", 0)),
                help=f"{fmt_int(units_by_status.get('automatisch', 0))} Einheiten")
    k[1].metric("Unsichere Fuzzy Matches (Prüfbedarf)", fmt_int(status_counts.get("Prüfbedarf", 0)),
                help=f"{fmt_int(units_by_status.get('Prüfbedarf', 0))} Einheiten")
    k[2].metric("Nicht zugeordnete Namen", fmt_int(status_counts.get("nicht zugeordnet", 0)),
                help=f"{fmt_int(units_by_status.get('nicht zugeordnet', 0))} Einheiten")
    k[3].metric("Einheiten ohne Netzbetreiberangabe", fmt_int((ds.mastr["match_status"] == "ohne Netzbetreiberangabe").sum()) if not ds.mastr.empty else "–")
    status_filter = st.multiselect("Status anzeigen", ["Prüfbedarf", "nicht zugeordnet", "automatisch"],
                                   default=["Prüfbedarf", "nicht zugeordnet"], key="dq_status")
    view = matches[matches["status"].isin(status_filter)].sort_values(["status", "score"], ascending=[True, False])
    view = view.rename(columns={"source_name": "Name im Register", "candidate": "Bester Kandidat", "score": "Score",
                                "method": "Methode", "status": "Status", "n_units": "Einheiten", "mw": "MW"})
    st.dataframe(styled_table(view[["Name im Register", "Bester Kandidat", "Score", "Methode", "Status", "Einheiten", "MW"]],
                              int_cols=["Einheiten"], mw_cols=["MW"], dec_cols=["Score"]),
                 hide_index=True, width="stretch")

# ---------------------------------------------------------------------------
# Datenabdeckung
# ---------------------------------------------------------------------------
st.subheader("Datenabdeckung je Zeitraum")
cov = metrics.coverage_by_month(ctx.gfk, ctx.mastr, win.start, win.end)
if cov.empty:
    empty_state()
else:
    left, right = st.columns(2)
    with left:
        st.plotly_chart(charts.bar(cov, "period", "gfk_netzbetreiber", title="Netzbetreiber mit Vorgangsdaten je Monat", y_title="Netzbetreiber"),
                        width="stretch", config=charts.plotly_config("abdeckung_netzbetreiber"))
    with right:
        st.plotly_chart(charts.bar(cov, "period", "mastr_einheiten", title="Registereinheiten je Monat", y_title="Einheiten"),
                        width="stretch", config=charts.plotly_config("abdeckung_register"))

st.subheader("Datenabdeckung je Netzbetreiber")
t = ctx.table_all
if t.empty:
    empty_state()
else:
    cov_op = t[["operator", "months_with_data", "months_expected", "completeness", "has_mastr", "gpi_components", "data_quality"]].copy()
    cov_op["has_mastr"] = cov_op["has_mastr"].map({True: "ja", False: "nein"})
    cov_op = cov_op.rename(columns={"operator": "Netzbetreiber", "months_with_data": "Monate mit Daten",
                                    "months_expected": "Monate im Zeitraum", "completeness": "Vollständigkeit",
                                    "has_mastr": "Registerdaten zugeordnet", "gpi_components": "GPI-Komponenten verfügbar",
                                    "data_quality": "Datenqualität"})
    st.dataframe(styled_table(cov_op.sort_values("Vollständigkeit"), share_cols=["Vollständigkeit"]), hide_index=True, width="stretch")

# ---------------------------------------------------------------------------
# Erkannte Spaltenzuordnung
# ---------------------------------------------------------------------------
with st.expander("Erkannte Spaltenzuordnung"):
    for key, mapping in [("gfk", ds.gfk_mapping), ("mastr", ds.mastr_mapping)]:
        labels = field_labels(key)
        st.markdown(f"**{ds.meta.get(key, {}).get('name', key)}**")
        st.dataframe(pd.DataFrame([{"Standardfeld": labels.get(k, k), "Spalte in der Datei": v} for k, v in mapping.items()]),
                     hide_index=True, width="stretch")

# ---------------------------------------------------------------------------
# Prüfliste
# ---------------------------------------------------------------------------
st.subheader("Prüfliste herunterladen")
issues = []
for key, report in [("Netzanschlussdaten", ds.gfk_report), ("Register", ds.mastr_report)]:
    if not report.issues.empty:
        issues.append(report.issues.assign(quelle=key))
issue_df = pd.concat(issues, ignore_index=True) if issues else pd.DataFrame(columns=["quelle", "zeile", "feld", "problem", "wert", "behandlung"])
issue_df = issue_df.rename(columns={"quelle": "Quelle", "zeile": "Zeile (Datei)", "feld": "Feld", "problem": "Problem",
                                    "wert": "Wert", "behandlung": "Behandlung"})
st.caption(f"{fmt_int(len(issue_df))} Einträge. Zeilennummern beziehen sich auf die Originaldatei (inkl. Kopfzeile).")
st.dataframe(issue_df.head(500), hide_index=True, width="stretch", height=300)
summary = pd.concat([ds.gfk_report.as_table().assign(Quelle="Netzanschlussdaten"),
                     ds.mastr_report.as_table().assign(Quelle="Register")], ignore_index=True)
match_export = ds.matches.rename(columns={"source_name": "Name im Register", "candidate": "Bester Kandidat", "score": "Score",
                                          "method": "Methode", "status": "Status", "n_units": "Einheiten", "mw": "MW",
                                          "source_norm": "Normalisiert", "matched_operator": "Übernommene Zuordnung"})
download_buttons({"Prüfliste": issue_df, "Zusammenfassung": summary, "Namenszuordnung": match_export},
                 "datenqualitaet_pruefliste", "", "dl_dq", label="Prüfliste")
source_box(ctx, expanded=True)
