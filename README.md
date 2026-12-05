# DUMAX Fleet Health Monitor

Automatización diaria que evalúa la **salud operativa de la flota GPS** consultando
la API de **Wialon**, clasifica cada unidad por tiempo sin transmitir, compara
contra la ejecución anterior y genera reportes (Excel, HTML, Markdown agregado y
CSV de incidencias). El correo va en **dry-run** por defecto.

> Reemplaza al script monolítico `legacy/generar_reporte.py`, conservando su
> funcionalidad y resolviendo sus problemas (errores silenciosos, zona horaria,
> HTML sin escape, configuración hardcodeada).

---

## Objetivo

- Consultar recursos y unidades de Wialon (solo lectura).
- Determinar el cliente/cuenta de cada unidad (`bact` → `avl_resource`).
- Calcular el tiempo desde la última transmisión y **clasificar** el estado.
- **Comparar** contra el snapshot anterior: nuevas incidencias, recuperadas,
  escaladas, reincidentes, unidades nuevas/ausentes, clientes bajo umbral.
- Generar reportes y notificar solo lo relevante.

## Arquitectura (resumen)

```
Wialon → extracción → normalización → clasificación → historial
       → comparación → reportes → notificación
```

| Módulo | Responsabilidad |
|---|---|
| `wialon_client.py` | Cliente HTTP solo lectura (login, reintentos, timeout, sin secretos en logs). |
| `normalization.py` | Mapa de recursos (`avl_resource`), cliente (`bact`), tipo de dispositivo, zona horaria. |
| `classification.py` | Estado operativo según reglas YAML (sin números mágicos). |
| `history.py` | Snapshots CSV diarios + estado actual. |
| `comparisons.py` | Transiciones contra el snapshot anterior + métricas. |
| `reporting/` | Excel, HTML (Jinja2 con escape), Markdown agregado, CSV. |
| `notifications/email_notifier.py` | Correo desacoplado, dry-run por defecto. |
| `pipeline.py` / `main.py` | Orquestación y punto de entrada. |

Detalle en [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Requisitos

- Python **3.10+** (probado en 3.10; CI usa 3.11).
- Dependencias: `requests`, `pandas`, `openpyxl`, `PyYAML`, `Jinja2`,
  `python-dotenv`, `tzdata` (zona horaria en Windows). Dev: `pytest`.

## Instalación local

```bash
# 1) (opcional) entorno virtual
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Linux/Mac: source .venv/bin/activate

# 2) instalar dependencias
pip install .            # o, si tu pip es viejo:
# pip install requests pandas openpyxl PyYAML Jinja2 python-dotenv tzdata pytest

# 3) configurar
cp .env.example .env                       # y rellena WIALON_TOKEN
cp config/reglas.example.yml config/reglas.yml          # opcional
cp config/exclusiones.example.yml config/exclusiones.yml # opcional
cp config/device_lifecycle.example.yml config/device_lifecycle.yml # opcional
```

> En Windows (PowerShell) usa `Copy-Item` en lugar de `cp`.

## Ejecución

```bash
# Corrida real (requiere WIALON_TOKEN en el entorno o en .env)
python main.py

# Corrida MOCK (sin token, datos de ejemplo) — útil para probar todo el flujo
MOCK=true python main.py          # Linux/Mac
# PowerShell:  $env:MOCK="true"; python main.py
```

Salidas en `reports/latest/`:

- `REPORTE_LOGISTICA.xlsx` — Excel operativo (7 hojas, incl. `Inventario Hardware`).
- `REPORTE_LOGISTICA.html` — tablero visual (abrir en navegador, sin servidor).
- `REPORTE_LOGISTICA.md` — Markdown **agregado** (seguro de publicar).
- `incidencias.csv` — incidencias detalladas.

Historial en `data/snapshots/YYYY-MM-DD.csv` y `data/current_state.csv`.

## Variables de entorno

| Variable | Descripción | Default |
|---|---|---|
| `WIALON_TOKEN` | Token de Wialon (**obligatorio** salvo `MOCK=true`). | — |
| `WIALON_HOST` | Endpoint de la API. | `https://hst-api.wialon.com/wialon/ajax.html` |
| `APP_TIMEZONE` | Zona horaria de los reportes. | `America/Mexico_City` |
| `RULES_CONFIG_PATH` | Ruta del YAML de reglas. | `config/reglas.yml` |
| `EXCLUSIONS_CONFIG_PATH` | Ruta del YAML de exclusiones. | `config/exclusiones.yml` |
| `DEVICE_LIFECYCLE_CONFIG_PATH` | Ruta del YAML de vigencia del hardware. | `config/device_lifecycle.yml` |
| `SERVICE_TARGET_PERCENT` | Override opcional del umbral (la fuente es el YAML). | `95` |
| `MOCK` | Corre con datos de ejemplo, sin token. | `false` |
| `LOG_LEVEL` | `DEBUG`/`INFO`/`WARNING`/`ERROR`. | `INFO` |
| `EMAIL_DRY_RUN` | Si `true`, **no** envía correos. | `true` |
| `EMAIL_ALWAYS_SEND` | Enviar aunque no haya novedades. | `false` |
| `SMTP_HOST/PORT/USER/PASSWORD` | Servidor SMTP. | — |
| `EMAIL_FROM/TO/CC` | Remitente y destinatarios (coma o `;`). | — |

> **Fuente de verdad de las reglas:** el archivo YAML (`config/reglas.yml`). Las
> horas de clasificación viven solo ahí para evitar duplicación.

## Reglas de clasificación

| Estado | Horas sin transmitir |
|---|---|
| `OPERANDO` | < 24 |
| `PREVENTIVO` | 24 – < 48 |
| `ATENCION` | 48 – < 72 |
| `CRITICO` | 72 – < 168 |
| `FUERA_DE_SERVICIO` | ≥ 168 |
| `SIN_HISTORIAL` | Nunca transmitió |

Editable en `config/reglas.yml`.

## Contrato de la API de Wialon (validado contra la cuenta real)

Verificado con una corrida real controlada (6226 unidades):

| Concepto | Valor |
|---|---|
| Cliente/cuenta operativo | **`unit['bact']`** resuelto contra `avl_resource` (coincide en 6226/6226) |
| Creador | `unit['crt']` (usuario, **no** recurso: 0/6226 en `avl_resource`); `creator_id`, solo diagnóstico |
| Último reporte | `lmsg.t` (se ignora `lmsg.pos` y el `pos` de nivel superior) |
| Nombre + UID | flag `1` (general) |
| `crt` / `bact` | flag `4` (billing) — **imprescindible**: con `1281` no llegan |
| Tipo de hardware (`hw`) | flag `256` (avanzado) |
| Combinación de flags de unidad | **`1285`** (`1 | 4 | 256 | 1024`) |
| Catálogo de tipos | `core/get_hw_types` con `params={}` |

> Nota: la guía inicial de Wialon Technical Care indicaba `1281` y cliente vía
> `crt`→`avl_resource`. La corrida real demostró que con `1281` el payload **no**
> trae `crt/bact`, y que quien resuelve contra `avl_resource` es **`bact`** (100 %),
> no `crt` (0 %). La implementación se ajustó a la evidencia: `1285` + cliente por
> `bact`.

> El estado de conexión oficial de Wialon (flag `2097152`) es distinto del tiempo
> desde el último mensaje. La clasificación DUMAX (OPERANDO…SIN_HISTORIAL) sigue
> basándose en `lmsg.t`; el estado oficial se añadiría en una fase posterior como
> indicador complementario (`wialon_connection_state`).

## Tipo de dispositivo y vigencia del hardware

En el administrador de Wialon la columna se llama **`Device type`**; en los reportes
internos se muestra como **`Tipo de dispositivo`** (p. ej. `Ruptela Eco5`,
`Queclink GV300`).

- **Obtención.** Cada unidad trae el ID interno del hardware en la propiedad `hw`.
  El nombre legible se resuelve contra el catálogo `core/get_hw_types` (`params={}`),
  que se consulta **una sola vez por ejecución** (no hay una llamada por unidad). Si
  el tipo no se resuelve: `device_type_name = "DESCONOCIDO"` (se conserva el
  `device_type_id` para diagnóstico).
- **Vigencia/renovación.** Wialon entrega el tipo, pero **DUMAX** decide si un
  equipo es vigente u obsoleto, en `config/device_lifecycle.yml` (con
  `*.example.yml` de respaldo). El sistema **no inventa obsolescencia**: lo no
  clasificado queda `POR_REVISAR / VALIDAR_MODELO`.
  - Estados: `VIGENTE`, `POR_REVISAR`, `OBSOLETO`, `DESCONOCIDO`.
  - Acciones: `CONSERVAR`, `REVISAR`, `RENOVAR`, `VALIDAR_MODELO`.
- **Conectividad ≠ vigencia.** Estar offline **no** implica que el hardware sea
  obsoleto: son dimensiones separadas (estado operativo vs. estado del hardware).
- **Markdown agregado.** El Markdown publicable solo incluye conteos de vigencia
  (vigentes / por revisar / obsoletos / tipos desconocidos); nunca tipos por
  unidad, UIDs ni IDs de hardware.

## Exclusiones

Configurables en `config/exclusiones.yml` por **cliente**, **unit_id**, **UID** o
**nombre exacto**, cada una con `reason`, `expires` (opcional) y `comment`. La lista
negra original (Partner Ejemplo: `10000001`, `10000002`, `10000003`) ya está migrada
en el `*.example.yml`.

## GitHub Actions

Workflow: [`.github/workflows/reporte_diario.yml`](.github/workflows/reporte_diario.yml)

- `workflow_dispatch` (manual) + `schedule` diario a las **08:00 America/Mexico_City**
  (= `0 14 * * *` UTC; México es UTC-6 todo el año desde 2022).
- Instala dependencias, **corre las pruebas**, genera reportes y los sube como
  **artifact privado** `reportes-<run_id>` (retención 14 días).
- **Persistencia del historial:** antes de ejecutar restaura el artifact
  `dumax-history` de la última corrida **exitosa de la misma rama** (vía CLI oficial
  `gh`); tras una corrida exitosa publica el **estado sanitizado** (JSON, solo
  campos mínimos no identificables) como `dumax-history` (retención 90 días). No se
  suben snapshots/reportes detallados como historial. Ver `docs/ARCHITECTURE.md`.
- Escribe un resumen en `GITHUB_STEP_SUMMARY`.
- Permisos mínimos (`contents: read`, `actions: read`); **no** hace commits.
- Correo en **modo seguro**: `EMAIL_DRY_RUN: "true"` fijado literalmente (una
  variable del repo no puede activar el envío real en esta fase).

### Secrets a crear en GitHub

| Secret | Uso |
|---|---|
| `WIALON_TOKEN` | Obligatorio. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | Solo si se habilita correo real. |
| `EMAIL_FROM`, `EMAIL_TO`, `EMAIL_CC` | Solo si se habilita correo real. |

> En esta fase `EMAIL_DRY_RUN`/`EMAIL_ALWAYS_SEND` están fijados en el workflow
> (`"true"`/`"false"`); el envío real se habilitará después con un cambio deliberado.

### Ejecutar el workflow manualmente

GitHub → pestaña **Actions** → *DUMAX Fleet Health - Reporte Diario* → **Run workflow**.
O con CLI: `gh workflow run "reporte_diario.yml"`.

## Pruebas

```bash
pytest            # 65 pruebas
```

## Seguridad

- El token se lee de variables de entorno; **nunca** se hardcodea ni se registra.
- `.gitignore` excluye `.env`, configs reales, snapshots, `current_state.csv` y
  los reportes detallados.
- El Markdown publicable es **agregado**: sin UIDs, nombres de unidad ni ubicaciones.
- El cliente Wialon es **solo lectura**; no usa `access_type=-1` ni operaciones de
  escritura.
- **Rotación de token:** genera un token nuevo en Wialon (User → Tokens), actualiza
  el secret `WIALON_TOKEN` en GitHub y/o tu `.env`, y revoca el anterior.

## Solución de problemas

| Síntoma | Causa / solución |
|---|---|
| `ConfigError: Falta WIALON_TOKEN` | Define `WIALON_TOKEN` o usa `MOCK=true`. |
| `ZoneInfoNotFoundError` en Windows | Instala `tzdata` (`pip install tzdata`). |
| Acentos "raros" en la consola | Es el codepage de la terminal; los archivos quedan en UTF-8. |
| El correo no se envía | Es lo esperado: `EMAIL_DRY_RUN=true` por defecto. |
| No detecta cambios día a día en CI | Resuelto (Fase 2.1): el historial sanitizado persiste vía artifact `dumax-history`. La **primera** corrida de una rama no tiene historial previo (es esperado). |

---

Migración desde el script anterior: [`docs/MIGRATION_FROM_LEGACY.md`](docs/MIGRATION_FROM_LEGACY.md).
Estado de implementación y pendientes: [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md).
