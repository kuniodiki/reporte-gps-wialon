import os
import requests
import json
import time
import pandas as pd
from datetime import datetime

# --- CONFIGURACIÓN ---
TOKEN = os.environ.get("WIALON_TOKEN")
WIALON_HOST = "https://hst-api.wialon.com/wialon/ajax.html"

# LISTA NEGRA: PARTNER EJEMPLO
# 10000001, 10000002,10000003
BLACKLIST_IDS = [10000001, 10000002, 10000003]

# --- FUNCIONES ---
def wialon_request(svc, params, sid=None):
    url_params = {"svc": svc, "params": json.dumps(params)}
    if sid: url_params["sid"] = sid
    try:
        response = requests.post(WIALON_HOST, data=url_params, timeout=60)
        return response.json()
    except Exception as e: return None

def main():
    if not TOKEN:
        print("Error: No hay Token configurado.")
        return

    print("🔐 Iniciando sesión...")
    login = wialon_request("token/login", {"token": TOKEN})
    if not login or "eid" not in login:
        print("❌ Fallo el login.")
        return
    sid = login["eid"]

    # 1. RECURSOS
    print("📂 Descargando Recursos...")
    res_params = {"spec":{"itemsType":"avl_resource","propName":"sys_name","propValueMask":"*","sortType":"sys_name"},"force":1,"flags":5,"from":0,"to":0}
    resources = wialon_request("core/search_items", res_params, sid)
    resource_map = {}
    if resources and "items" in resources:
        for r in resources["items"]: resource_map[r["id"]] = r["nm"]

    # 2. USUARIOS
    print("👤 Descargando Usuarios...")
    user_params = {"spec":{"itemsType":"user","propName":"sys_name","propValueMask":"*","sortType":"sys_name"},"force":1,"flags":5,"from":0,"to":0}
    users = wialon_request("core/search_items", user_params, sid)
    user_db = {} 
    temp_user_names = {}
    if users and "items" in users:
        for u in users["items"]: temp_user_names[u["id"]] = u["nm"]
    if users and "items" in users:
        for u in users["items"]:
            user_db[u["id"]] = {
                "id": u["id"],
                "name": u["nm"],
                "creator": temp_user_names.get(u.get("crt", 0), "System/Root"),
                "account": resource_map.get(u.get("bact", 0), "Sin Cuenta")
            }

    # 3. UNIDADES
    print("🚛 Descargando flota...")
    unit_params = {"spec":{"itemsType":"avl_unit","propName":"sys_name","propValueMask":"*","sortType":"sys_name"},"force":1,"flags":1029,"from":0,"to":0}
    units_resp = wialon_request("core/search_items", unit_params, sid)
    
    if not units_resp or "items" not in units_resp: return

    report_data = {}
    now = time.time()
    
    # Listas para Excel
    excel_summary = []
    excel_details = []

    print(f"📊 Procesando {len(units_resp['items'])} unidades...")

    for u in units_resp["items"]:
        try:
            owner_id = u.get("crt", 0)
            if owner_id == 0: owner_id = u.get("bact", 0)

            # --- FILTRO DE CLIENTES EXCLUIDOS ---
            if owner_id in BLACKLIST_IDS:
                continue # Saltamos esta unidad si es de un cliente vetado
            # ------------------------------------

            if owner_id in user_db: client_info = user_db[owner_id]
            elif owner_id in resource_map:
                client_info = {"id": owner_id, "name": resource_map[owner_id], "creator": "-", "account": resource_map[owner_id]}
            else:
                client_info = {"id": owner_id, "name": f"Desconocido ({owner_id})", "creator": "-", "account": "-"}
            
            cid = client_info["id"]
            if cid not in report_data:
                report_data[cid] = {"info": client_info, "total": 0, "online": 0, "offline_list": []}
            
            report_data[cid]["total"] += 1
            lmsg = u.get("lmsg") or {}
            last_time = lmsg.get("t", 0)
            diff = now - last_time
            
            unit_name = u.get("nm", "Sin Nombre")
            uid = u.get("uid", "Sin UID")

            if diff < 86400:
                report_data[cid]["online"] += 1
            else:
                date_str = datetime.fromtimestamp(last_time).strftime('%Y-%m-%d %H:%M') if last_time > 0 else "NUNCA"
                try: hours = round(diff / 3600, 1) 
                except: hours = 0
                
                # Agregar a lista interna
                report_data[cid]["offline_list"].append({
                    "name": unit_name, "uid": uid, "last_seen": date_str, "hours": hours
                })

                # Agregar fila para EXCEL (Detalle)
                excel_details.append({
                    "Cliente": client_info["name"],
                    "Cuenta": client_info["account"],
                    "Unidad": unit_name,
                    "UID": uid,
                    "Última Conexión": date_str,
                    "Horas Offline": hours
                })

        except: continue

    # ---------------------------------------------------------
    # PARTE 1: GENERAR EXCEL (.xlsx)
    # ---------------------------------------------------------
    for cid, data in report_data.items():
        info = data["info"]
        total = data["total"]
        online = data["online"]
        offline = len(data["offline_list"])
        perc = (online / total) * 100 if total > 0 else 0
        
        excel_summary.append({
            "ID Cliente": info["id"],
            "Cuenta": info["account"],
            "Creador": info["creator"],
            "Nombre Cliente": info["name"],
            "Total Flota": total,
            "Online": online,
            "Offline": offline,
            "% Servicio": round(perc, 2)
        })

    df_sum = pd.DataFrame(excel_summary)
    if not df_sum.empty:
        df_sum = df_sum.sort_values(by="Total Flota", ascending=False)
    
    df_det = pd.DataFrame(excel_details)
    if not df_det.empty:
        df_det = df_det.sort_values(by="Horas Offline", ascending=False)

    with pd.ExcelWriter("REPORTE_LOGISTICA.xlsx") as writer:
        df_sum.to_excel(writer, sheet_name="Resumen General", index=False)
        df_det.to_excel(writer, sheet_name="Detalle Fallas", index=False)
    
    print("✅ Excel generado: REPORTE_LOGISTICA.xlsx")

    # ---------------------------------------------------------
    # PARTE 2: GENERAR HTML BONITO (Estilo Markdown/Web)
    # ---------------------------------------------------------
    sorted_clients = sorted(report_data.values(), key=lambda item: item['total'], reverse=True)
    
    html_content = f"""
    <html>
    <head>
        <style>
            body {{ font-family: Arial, sans-serif; color: #333; }}
            h2 {{ color: #2c3e50; border-bottom: 2px solid #eee; padding-bottom: 10px; }}
            table {{ border-collapse: collapse; width: 100%; margin-bottom: 20px; font-size: 14px; }}
            th {{ background-color: #f2f2f2; border: 1px solid #ddd; padding: 8px; text-align: center; }}
            td {{ border: 1px solid #ddd; padding: 8px; text-align: center; }}
            tr:nth-child(even) {{ background-color: #f9f9f9; }}
            .green {{ color: green; font-weight: bold; }}
            .yellow {{ color: orange; font-weight: bold; }}
            .red {{ color: red; font-weight: bold; }}
            .header-row {{ background-color: #004d99; color: white; }}
        </style>
    </head>
    <body>
        <h2>📊 Tablero de Control Logístico (GPS)</h2>
        <p><strong>Actualizado:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M')}</p>
        <p><em>Nota: Se adjunta archivo Excel con el detalle completo.</em></p>
        
        <h3>🏆 Resumen por Cliente</h3>
        <table>
            <tr class="header-row">
                <th>ID</th><th>Cuenta</th><th>Creador</th><th>Nombre</th><th>Total</th><th>✅ On</th><th>⚠️ Off</th><th>% Serv</th>
            </tr>
    """

    for row in sorted_clients:
        info = row["info"]
        total = row["total"]
        perc = (row["online"] / total) * 100 if total > 0 else 0
        
        color_class = "green" if perc >= 95 else "yellow" if perc >= 80 else "red"
        
        html_content += f"""
            <tr>
                <td>{info['id']}</td>
                <td>{info['account']}</td>
                <td>{info['creator']}</td>
                <td style="text-align:left"><strong>{info['name']}</strong></td>
                <td>{total}</td>
                <td>{row['online']}</td>
                <td>{len(row['offline_list'])}</td>
                <td class="{color_class}">{perc:.1f}%</td>
            </tr>
        """

    html_content += """
        </table>
        <h3>🛠️ Detalle de Unidades Offline</h3>
    """

    for row in sorted_clients:
        off_list = row["offline_list"]
        if not off_list: continue
        
        perc = (row["online"] / row["total"]) * 100
        html_content += f"""
            <p style="background:#eee; padding:5px;"><strong>👤 {row['info']['name']}</strong> (Servicio: {perc:.1f}%) - Faltan {len(off_list)} unidades:</p>
            <table>
                <tr><th>Unidad</th><th>UID</th><th>Última Conexión</th><th>Hrs Offline</th></tr>
        """
        
        def sort_key(x):
            h = x['hours']
            if h == "∞": return 999999
            if h == "Err": return 0
            return h
        off_list.sort(key=sort_key, reverse=True)

        for u in off_list:
            html_content += f"<tr><td style='text-align:left'>{u['name']}</td><td>{u['uid']}</td><td>{u['last_seen']}</td><td>{u['hours']}</td></tr>"
        
        html_content += "</table>"

    html_content += "</body></html>"

    with open("REPORTE_LOGISTICA.html", "w", encoding="utf-8") as f:
        f.write(html_content)

    print("✅ Reporte HTML generado exitosamente.")
    wialon_request("core/logout", {}, sid)

if __name__ == "__main__":
    main()
