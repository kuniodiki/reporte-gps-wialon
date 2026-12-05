# Migración desde `legacy/generar_reporte.py`

El script original se conserva íntegro en `legacy/generar_reporte.py` como
referencia funcional (también recuperable vía Git).

## Equivalencias funcionales

| Legacy | Nuevo sistema |
|---|---|
| Login con `token/login`, `sid` | `WialonClient` (context manager, logout garantizado) |
| `core/search_items` recursos/unidades | `WialonClient.search_resources/units` (sin usuarios) |
| Propietario `crt` → `bact` | Cliente = `bact` contra `avl_resource` (`resolve_owner`, validado real); `crt`=creador (diagnóstico) |
| Offline si `diff >= 86400` (24 h) | Clasificación multinivel desde `reglas.yml` |
| `BLACKLIST_IDS` (Partner Ejemplo) | `config/exclusiones.yml` (con motivo y vencimiento) |
| — | Tipo de dispositivo (`unit.hw` → `core/get_hw_types`) + vigencia de hardware (`config/device_lifecycle.yml`) |
| Excel 2 hojas | Excel 7 hojas con formato (incl. `Inventario Hardware`) |
| HTML por concatenación | HTML con Jinja2 **escapado** |
| — | Markdown agregado + CSV de incidencias |
| — | Historial + comparación día a día |
| Correo siempre (en CI) | Correo dry-run por defecto, solo con novedad |

## Diferencias de comportamiento (importantes)

1. **Zona horaria.** El legacy usaba `datetime.fromtimestamp()` (hora del runner,
   UTC en GitHub). El nuevo sistema fija `America/Mexico_City` para todo lo visible.
2. **Errores.** El legacy hacía `except: continue` / `except: return None`,
   ocultando fallos. Ahora se acumulan en `RunResult.errors` y se resumen al final.
3. **Estados.** Antes solo online/offline; ahora OPERANDO / PREVENTIVO / ATENCION /
   CRITICO / FUERA_DE_SERVICIO / SIN_HISTORIAL.
4. **Flags Wialon (validado contra la cuenta real).** Unidades usan **`1285`**
   (`general 1 | billing 4 | avanzado 256 | lastMessage 1024`): `1` trae nombre/UID,
   `4` trae `crt/bact` (imprescindible: con `1281` no llegan), `256` trae `hw`, `1024`
   trae `lmsg`. La posición está dentro de `lmsg` (y `pos` superior) y se descarta
   (solo se lee `lmsg.t`).
5. **Cliente y cuenta.** `client_id = bact` (recurso `avl_resource`; coincide en
   6226/6226 reales). `crt` es el **creador (usuario)** — `crt` no es un recurso
   (0/6226) — y se guarda como `creator_id` (diagnóstico), sin identificar al cliente.
   Si `bact` no tiene recurso → `CLIENTE_NO_RESUELTO` (la unidad no se descarta). Ya
   no se consultan usuarios.
6. **Tipo de dispositivo.** Nuevo respecto al legacy: se resuelve `unit['hw']`
   contra el catálogo `core/get_hw_types` (`params={}`, una sola llamada) y se
   muestra como `Tipo de dispositivo`. La vigencia/renovación la define DUMAX en
   `config/device_lifecycle.yml` (no la infiere Wialon ni el sistema).
7. **Privacidad.** El Markdown publicable ya no incluye nombres de cliente, UIDs,
   tipos por unidad ni conteos por cliente; solo agregados (incluye conteos de
   vigencia del hardware).

## Qué se conserva

- La identificación del **cliente/cuenta** (ahora `bact` → `avl_resource`, validado
  contra la cuenta real) y del **creador** (`crt`, como diagnóstico).
- La generación de Excel, HTML, resumen por cliente y detalle de unidades offline.
- La exclusión de los clientes de Partner Ejemplo.

## Reactivar el comportamiento legacy

No es necesario, pero el script sigue siendo ejecutable:
`WIALON_TOKEN=... python legacy/generar_reporte.py` (genera en la raíz).
