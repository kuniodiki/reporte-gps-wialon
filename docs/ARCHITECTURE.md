# Arquitectura — DUMAX Fleet Health Monitor

## Flujo

```
Wialon
  → extracción        (wialon_client.py)
  → normalización     (normalization.py)
  → clasificación     (classification.py)
  → historial         (history.py)
  → comparación       (comparisons.py)
  → reportes          (reporting/*)
  → notificación      (notifications/email_notifier.py)
```

La orquestación vive en `pipeline.py`; `main.py` solo arma configuración, logging
y el código de salida.

## Principios

- **Separación extracción / transformación / presentación.** El cliente Wialon no
  sabe de reportes; los reportes no llaman a la API.
- **Configuración fuera del código.** Umbrales y exclusiones en YAML; secretos y
  parámetros de ejecución en variables de entorno.
- **Sin números mágicos.** Los tramos de clasificación se cargan de `reglas.yml`.
- **Errores explícitos.** Una unidad que falla se registra en `RunResult.errors`,
  no se descarta en silencio. Los fallos críticos abortan con código ≠ 0.
- **Seguro por defecto.** Correo en dry-run; solo lectura sobre Wialon; secretos
  redactados en logs.

## Módulos

### `config.py`
Carga y valida: `AppConfig` (entorno), `ClassificationRules`, `Exclusions` y
`DeviceLifecyclePolicy` (YAML), `EmailConfig`. Si los YAML reales no existen, cae a
los `*.example.yml`.

### `wialon_client.py`
`WialonClient` como **context manager**: login en `__enter__`, `logout` garantizado
en `__exit__`. Reintentos con backoff ante timeout / 5xx / JSON inválido / errores
transitorios de Wialon; errores no reintetables (acceso denegado, sesión inválida)
fallan de inmediato. Flags de unidad: **`1285`** (`general 1 | billing 4 |
avanzado 256 | lastMessage 1024`, validado vs. la cuenta real) — `1` trae `id/nm/uid`,
`4` trae `crt/bact` (sin este bit no llegan), `256` trae `hw`, `1024` trae `lmsg`. La
posición viaja dentro de `lmsg` (y en `pos` de nivel superior) y se descarta en la
normalización. `get_hw_types` (con `params={}`) trae el catálogo de tipos en una sola
llamada. Solo recursos `avl_resource` (ya no se consultan usuarios).

### `normalization.py`
Construye `resource_map` (de `avl_resource`) y `device_types_by_id` (catálogo de
tipos de dispositivo), resuelve el **cliente/cuenta** (`unit['bact']` → recurso;
validado: coincide en el 100 % de las unidades reales) y el **tipo de dispositivo**
(`unit['hw']` → nombre legible), y convierte a `RawUnit`. `crt` (creador/usuario) se
guarda como `creator_id` (diagnóstico) y NUNCA identifica al cliente. Cliente sin
recurso → `CLIENTE_NO_RESUELTO` (no se descarta la unidad). Del último mensaje lee
**solo** `lmsg.t`: nunca `lmsg.pos`. Utilidades de tiempo con `zoneinfo`.

### `classification.py`
`classify_status(horas, reglas)` y `check_exclusion(unit, exclusiones)`. Produce
`ProcessedUnit` con estado operativo, prioridad y marcas de exclusión, y aplica la
**política de vigencia del hardware** (`DeviceLifecyclePolicy.classify`). El estado
operativo (conectividad) y el del hardware (vigencia) son **dimensiones separadas**.

### Tipo de dispositivo y vigencia del hardware
- **`Device type` → `Tipo de dispositivo`.** En Wialon la columna se llama
  `Device type`; en los reportes en español se muestra como `Tipo de dispositivo`.
- **Obtención.** El ID interno está en la propiedad `hw` de cada unidad. El nombre
  legible se resuelve contra el catálogo `core/get_hw_types`
  (`WialonClient.get_hw_types`), cargado **una sola vez por ejecución** en el mapa
  `device_types_by_id: dict[int, str]`. **No** hay una llamada por unidad. Sin
  resolución: `device_type_name = "DESCONOCIDO"` (se conserva `device_type_id`).
- **Vigencia.** Wialon entrega el tipo, pero **no** decide si un equipo es vigente
  u obsoleto: eso lo define **DUMAX** en `config/device_lifecycle.yml`
  (`config.load_device_lifecycle`). El sistema **no inventa obsolescencia**; lo no
  clasificado queda `POR_REVISAR / VALIDAR_MODELO`.

### `history.py` + `comparisons.py`
`history` persiste snapshots CSV **detallados** (con datos de cliente; locales,
ignorados por Git) y carga el snapshot **estrictamente anterior**. `comparisons`
rellena las transiciones por unidad (nueva incidencia, recuperación, escalamiento,
reincidencia, nueva, ausente) y agrega resúmenes por cliente y métricas globales en
`RunResult`.

### `ci_state.py` (historial sanitizado para CI)
Cada runner de GitHub Actions parte de un **checkout limpio**, por lo que los
snapshots locales no persisten entre corridas. Para que las comparaciones día a día
funcionen en CI sin filtrar datos, `ci_state` mantiene un **estado mínimo
sanitizado** en JSON versionado (`schema_version`): por unidad solo `unit_id`,
`status`, `priority`, `consecutive_offline_days`, `is_recovered`. **Nunca** incluye
nombres, UID, tipo de dispositivo, cuentas, coordenadas, token ni sid — únicamente
lo necesario para reconstruir `PreviousState`.

- **Local vs. CI:** los snapshots CSV detallados son la fuente local; el estado
  sanitizado (`data/ci_state/current_state.json`, ignorado) es el que persiste en
  CI. El pipeline usa el snapshot local si existe y, si no, cae al estado
  sanitizado restaurado.
- **Restauración (workflow):** antes de ejecutar, el workflow busca la última
  corrida **exitosa de la misma rama** (CLI oficial `gh`), descarga su artifact
  `dumax-history`, lo valida y, si es inválido/ausente, parte de cero (primera
  ejecución, con aviso).
- **Publicación (workflow):** tras una corrida exitosa (extracción y conciliación
  OK, reportes generados) sube **solo** `current_state.json` como artifact
  `dumax-history` (retención 90 días). Si el pipeline falla, no se publica.

### `reporting/`
`excel_report` (openpyxl: autofiltro, congelado, formatos), `html_report` (Jinja2
con **autoescape**), `markdown_report` (agregado, sin datos sensibles), `csv_report`.

### `notifications/email_notifier.py`
Decide si enviar (novedad o `always_send`), respeta dry-run, adjunta el Excel solo
en envío real. SSL en puerto 465, STARTTLS en otros.

## Modelo de datos

`RawUnit` → `ProcessedUnit` → agregados (`ClientSummary`, `RunResult`). Ver
`models.py`. Se usan `dataclasses` por simplicidad y cero dependencias extra.
