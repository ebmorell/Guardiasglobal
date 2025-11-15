import streamlit as st
import pandas as pd
from datetime import datetime
from ortools.sat.python import cp_model
import io

st.set_page_config(page_title="Asignador de Guardias", layout="wide")
st.title("🩺 Asignador de Guardias Médicas")

archivo = st.file_uploader("📤 Sube el archivo Excel con vacaciones y especialidad", type=["xlsx"])

if archivo:
    vacaciones_df = pd.read_excel(archivo)
    vacaciones_df["Fecha inicio"] = pd.to_datetime(vacaciones_df["Fecha inicio"])
    vacaciones_df["Fecha fin"] = pd.to_datetime(vacaciones_df["Fecha fin"])

    medicos_df = vacaciones_df.drop_duplicates(subset="Medico")[["Medico", "especialidad"]].copy()
    medicos = medicos_df["Medico"].tolist()
    especialidades = medicos_df["especialidad"].tolist()
    medico_idx = {m: i for i, m in enumerate(medicos)}
    especialidad_dict = dict(zip(medicos, especialidades))

    st.subheader("📆 Periodo de guardias")
    start_date = st.date_input("Inicio", datetime(2025, 7, 1))
    end_date = st.date_input("Fin", datetime(2025, 9, 30))

    calendar = pd.DataFrame({"Fecha": pd.date_range(start=start_date, end=end_date, freq='D')})
    calendar["Tipo de día"] = calendar["Fecha"].apply(lambda x: "Fin de semana" if x.weekday() >= 5 else "Laborable")
    calendar["Mes"] = calendar["Fecha"].dt.to_period("M")

    st.subheader("🎉 Días festivos")
    festivos = st.multiselect(
        "Selecciona los días festivos:",
        options=calendar["Fecha"],
        format_func=lambda x: x.strftime("%A %d/%m/%Y")
    )
    calendar["Tipo de día"] = calendar.apply(
        lambda row: "Festivo" if row["Fecha"] in festivos else row["Tipo de día"], axis=1
    )

    st.header("⚙️ Parámetros de asignación")
    dias_entre_guardias = st.slider("📆 Días mínimos entre guardias", 1, 5, 3)
    max_guardias_mes = st.slider("📅 Máximo de guardias por mes", 1, 10, 4)
    medicos_por_dia = st.slider("👥 Número de médicos por día", 1, 5, 3)
    evitar_misma_especialidad = st.checkbox("🚫 Evitar coincidencia de misma especialidad", value=True)

    # 🔹 NUEVA SECCIÓN: Grupos prioritarios
    st.subheader("👥 Grupos prioritarios de guardias (opcional)")
    usar_grupos = st.checkbox("Usar grupos prioritarios de médicos", value=False)

    grupos_prioritarios = []
    tam_grupo = None

    if usar_grupos:
        tam_grupo = st.number_input(
            "¿De cuántos médicos es cada grupo?",
            min_value=1,
            max_value=medicos_por_dia,
            value=medicos_por_dia,
            step=1
        )

        st.info(
            "Introduce los grupos prioritarios, **un grupo por línea**, con los nombres separados por comas.\n\n"
            "Ejemplo:\n"
            "Dr A, Dr B, Dr C\n"
            "Dr D, Dr E, Dr F"
        )

        grupos_texto = st.text_area(
            "Grupos (un grupo por línea)",
            height=150,
            placeholder="Médico 1, Médico 2, Médico 3\nMédico 4, Médico 5, Médico 6"
        )

        if grupos_texto.strip():
            for linea in grupos_texto.splitlines():
                miembros = [m.strip() for m in linea.split(",") if m.strip()]
                if miembros:
                    grupos_prioritarios.append(miembros)

        # Cuando usamos grupos, igualamos el nº de médicos por día al tamaño del grupo
        if tam_grupo is not None:
            medicos_por_dia = tam_grupo
            st.caption("➡ Al usar grupos prioritarios, el número de médicos por día se ajusta al tamaño del grupo.")

    st.subheader("🔒 Restricciones individuales")
    with st.expander("➕ Añadir restricciones personalizadas"):
        restricciones_individuales = []
        num_restricciones = st.number_input("¿Cuántas restricciones quieres añadir?", min_value=0, max_value=50, value=0)
        for i in range(num_restricciones):
            col1, col2 = st.columns(2)
            with col1:
                nombre = st.selectbox(f"👤 Médico #{i+1}", options=medicos, key=f"medico_{i}")
            with col2:
                fecha_restringida = st.date_input(f"📅 Día bloqueado", key=f"fecha_{i}")
            restricciones_individuales.append((nombre, fecha_restringida))

    if st.button("📅 Generar calendario de guardias"):
        num_dias = len(calendar)
        num_medicos = len(medicos)
        model = cp_model.CpModel()
        x = {(m, d): model.NewBoolVar(f"x_{m}_{d}") for m in range(num_medicos) for d in range(num_dias)}

        # 1. Médicos por día
        for d in range(num_dias):
            model.Add(sum(x[m, d] for m in range(num_medicos)) == medicos_por_dia)

        # 2. Vacaciones
        for _, row in vacaciones_df.iterrows():
            m = medico_idx[row["Medico"]]
            for d in range(num_dias):
                fecha = calendar.iloc[d]["Fecha"]
                if row["Fecha inicio"] <= fecha <= row["Fecha fin"]:
                    model.Add(x[m, d] == 0)

        # 3. Restricciones individuales
        for nombre, fecha_restringida in restricciones_individuales:
            fecha = pd.to_datetime(fecha_restringida)
            if nombre in medico_idx and fecha in calendar["Fecha"].values:
                m = medico_idx[nombre]
                d = calendar[calendar["Fecha"] == fecha].index[0]
                model.Add(x[m, d] == 0)

        # 4. Mínimos días entre guardias
        for m in range(num_medicos):
            for d in range(num_dias - dias_entre_guardias):
                model.Add(sum(x[m, d+i] for i in range(dias_entre_guardias+1)) <= 1)

        # 5. Máximo guardias al mes
        meses = calendar["Mes"].unique()
        for m in range(num_medicos):
            for mes in meses:
                dias_mes = calendar[calendar["Mes"] == mes].index.tolist()
                model.Add(sum(x[m, d] for d in dias_mes) <= max_guardias_mes)

        # 6. Reparto equitativo total
        total_guardias = num_dias * medicos_por_dia
        min_guardias = total_guardias // num_medicos
        max_guardias_total = min_guardias + (1 if total_guardias % num_medicos > 0 else 0)
        for m in range(num_medicos):
            model.Add(sum(x[m, d] for d in range(num_dias)) >= min_guardias)
            model.Add(sum(x[m, d] for d in range(num_dias)) <= max_guardias_total)

        # 7. Reparto equitativo fines de semana
        fds_indices = [i for i, tipo in enumerate(calendar["Tipo de día"]) if tipo == "Fin de semana"]
        total_fds_guardias = len(fds_indices) * medicos_por_dia
        if num_medicos > 0:
            min_fds = total_fds_guardias // num_medicos
            max_fds = min_fds + (1 if total_fds_guardias % num_medicos > 0 else 0)
            for m in range(num_medicos):
                model.Add(sum(x[m, d] for d in fds_indices) >= min_fds)
                model.Add(sum(x[m, d] for d in fds_indices) <= max_fds)

        # 8. No repetir especialidad en un mismo día
        if evitar_misma_especialidad:
            especialidades_unicas = list(set(especialidades))
            for d in range(num_dias):
                for esp in especialidades_unicas:
                    indices = [i for i, med in enumerate(medicos) if especialidad_dict[med] == esp]
                    if len(indices) > 1:
                        model.Add(sum(x[m, d] for m in indices) <= 1)

        # 9. Grupos prioritarios – intentar mantener siempre las mismas personas juntas
        grupos_indices = []
        if usar_grupos and grupos_prioritarios:
            for g in grupos_prioritarios:
                # Validar tamaño de grupo y nombres
                if tam_grupo is not None and len(g) != tam_grupo:
                    continue
                try:
                    idxs = [medico_idx[nombre] for nombre in g]
                except KeyError:
                    # Algún nombre no coincide con la lista de médicos → se descarta el grupo
                    continue
                grupos_indices.append(idxs)

        group_match = {}
        if grupos_indices:
            # Variable group_match[g, d] = 1 si el grupo g se usa exactamente ese día
            for g_id, grupo in enumerate(grupos_indices):
                for d in range(num_dias):
                    var = model.NewBoolVar(f"grupo_{g_id}_dia_{d}")
                    group_match[(g_id, d)] = var

                    # Si el grupo se activa ese día, todos sus miembros están de guardia
                    for m in grupo:
                        model.Add(x[m, d] >= var)

                    # Y ningún médico fuera del grupo puede estar si el grupo se activa
                    no_miembros = [m for m in range(num_medicos) if m not in grupo]
                    for m in no_miembros:
                        model.Add(x[m, d] <= 1 - var)

            # A lo sumo un grupo prioritario completo por día
            for d in range(num_dias):
                model.Add(
                    sum(group_match[(g_id, d)] for g_id in range(len(grupos_indices))) <= 1
                )

            # Objetivo: maximizar el número de días donde se usa alguno de los grupos prioritarios
            model.Maximize(
                sum(group_match[(g_id, d)]
                    for g_id in range(len(grupos_indices))
                    for d in range(num_dias))
            )

        # Resolver
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 60.0
        status = solver.Solve(model)

        if status in [cp_model.OPTIMAL, cp_model.FEASIBLE]:
            resultados = []
            for d in range(num_dias):
                fecha = calendar.iloc[d]["Fecha"]
                tipo = calendar.iloc[d]["Tipo de día"]
                medicos_dia = [medicos[m] for m in range(num_medicos) if solver.Value(x[m, d]) == 1]
                while len(medicos_dia) < medicos_por_dia:
                    medicos_dia.append("")
                fila = {"Fecha": fecha, "Tipo de día": tipo}
                for i in range(medicos_por_dia):
                    fila[f"Médico {i+1}"] = medicos_dia[i]
                resultados.append(fila)

            df_final = pd.DataFrame(resultados)
            st.success("✅ Guardias generadas correctamente")
            st.dataframe(df_final)

            # Descargar Excel
            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
                df_final.to_excel(writer, index=False, sheet_name="Guardias")
            output.seek(0)

            st.download_button(
                label="📥 Descargar Excel",
                data=output,
                file_name="Guardias_por_dia.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
        else:
            st.error("❌ No se encontró una solución factible. Prueba relajando alguna restricción.")
