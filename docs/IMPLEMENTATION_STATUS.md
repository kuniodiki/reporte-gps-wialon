# Estado de implementación

_Actualizado: 2026-06-17 — rama `feature/dumax-fleet-health-v2`._

## Completado (Fase 2.1 — Persistencia del historial entre corridas de CI)

Resuelve el **riesgo #1** (el historial no persistía en GitHub Actions).

- [x] **Estado sanitizado de CI** (`src/dumax_fleet_health/ci_state.py`, JSON
      versionado `schema_version=1`) separado de los snapshots locales detallados.
      Por unidad guarda SOLO: `unit_id, status, priority, consecutive_offline_days,
      is_recovered` (lo mínimo para nueva incidencia, recuperación, escalamiento,
      reincidencia, días consecutivos y unidad ausente). **Nunca** incluye cliente,
      unidad, UID, tipo de dispositivo, cuenta, coordenadas, token ni sid.
- [x] Ruta `data/ci_state/current_state.json` (ignorada por Git). El pipeline usa
      el snapshot local detallado si existe; si no (checkout limpio de CI), cae al
      estado sanitizado restaurado. Funciona sin historial, en local, con `MOCK` y
      con Wialon real.
- [x] **Workflow canónico actualizado** (sin crear otro): restaura el artifact
      `dumax-history` de la **última corrida exitosa de la misma rama** (CLI oficial
      `gh`, no acciones de terceros), lo valida (existencia, JSON, versión,
      estructura) y lo descarta si es inválido (parte de cero, con advertencia).
      Publica `dumax-history` (retención 90 días) **solo** si la corrida fue exitosa;
      sube únicamente el JSON sanitizado (ya no se sube el snapshot CSV sensible).
- [x] Concurrencia `dumax-fleet-health-${{ github.ref }}`; permisos mínimos
      (`contents: read`, `actions: read`); `EMAIL_DRY_RUN: "true"` literal; un solo
      `schedule` + un solo `workflow_dispatch`; sin trigger `push`.
- [x] **90 pruebas pasan** (+17: primera ejecución, carga válida, JSON corrupto,
      versión no soportada, unidad nueva/incidencia/recuperación/escalamiento/
      reincidencia/consecutivos/ausente, flota vacía, conciliación, fallo no publica
      estado, privacidad del JSON, rama, dry-run). Simulación de 2 días: día 1
      primera ejecución; día 2 detecta 1 nueva incidencia, 1 recuperación, 1
      escalamiento, consecutivos 1→2, 1 ausente y 1 nueva, conciliación OK.

## Completado (Fase 1.4 — Exclusión de flotas partner)

- [x] **Partner Ejemplo (partner) excluido** correctamente con el nuevo modelo de
      cliente (`client_id = bact`). La lista histórica apuntaba a IDs de creador
      (legacy) que ya no resuelven; se reemplazó por los **IDs de recurso reales**
      (`bact`) detectados en la corrida real, más una **defensa secundaria por
      nombre de cliente exacto normalizado** (`client_names`, sin substring).
- [x] `config/exclusiones.example.yml` (versionado) y `config/exclusiones.yml`
      sincronizados; el ejemplo permite a CI aplicar la exclusión sin el archivo
      local. Motivo: `Partner fuera del alcance operativo`.
- [x] Los excluidos se **descargan, normalizan y cuentan** (conciliación) con
      `is_excluded=True`, pero **no** entran en resumen, % de servicio, incidencias,
      críticos, recuperadas, Detalle, **Inventario Hardware**, HTML, correo, CSV ni
      Markdown. Aparecen **solo** en la hoja Excel `Exclusiones`. Se corrigieron
      `hardware_inventory` y `build_client_summaries` para ignorar excluidos.
- [x] **73 pruebas pasan** (+8 de exclusión partner). Validación real (sanitizada):
      recibido=6226, **operativo=5010**, **excluido=1216 (partner=1216)**, errores=0,
      conciliación OK; partner ausente de HTML/CSV/Markdown/Inventario y presente en
      `Exclusiones` (1216 filas); 354 clientes operativos siguen apareciendo; % de
      servicio pasó de 74.2 % a 76.6 % al dejar de inflarse.

## Completado (Fase 1.3 — Validación real y corrección del contrato)

Una corrida real controlada (`MOCK=false`, `EMAIL_DRY_RUN=true`, 6226 unidades)
**refutó** la guía de la Fase 1.2 y se corrigió a la evidencia:

| Tema | Guía previa (1.2) | Realidad (validada) | Implementado |
|---|---|---|---|
| Flags de unidad | `1281` (`1\|256\|1024`) | con `1281` **no** llegan `crt/bact` | **`1285`** (`1\|4\|256\|1024`) |
| Cliente/cuenta | `crt` → `avl_resource` | `crt` ∈ recursos: **0/6226**; `bact` ∈ recursos: **6226/6226** | cliente = `bact` → `avl_resource` |
| `crt` | cliente | creador (usuario) | `creator_id`, solo diagnóstico |
| Catálogo | `get_hw_types` `params={}` | igual | igual |
| Último reporte | `lmsg.t` | igual (se ignora `lmsg.pos` y `pos` superior) | igual |

- [x] **Flags `1281` → `1285`** (se restituye el bit billing `4`, imprescindible
      para `crt/bact`).
- [x] **Cliente/cuenta = `bact`** resuelto contra `avl_resource`. `crt` pasa a
      `creator_id` (diagnóstico). Sin recurso para `bact` → `CLIENTE_NO_RESUELTO`
      (la unidad no se descarta).
- [x] **65 pruebas pasan** (contrato actualizado: `_FLAGS_UNIT == 1285`, resolución
      por `bact`, `crt` no identifica al cliente). Pipeline mock (exit 0): recursos=3,
      catálogo=4, **1** DESCONOCIDO, **1** cliente no resuelto, 1 excluido.
- [x] **Prueba real exitosa** (sanitizada): recursos=673, catálogo=4302,
      unidades=6226, **clientes resueltos 6226/6226** (355 distintos), UID 6213/6226,
      `hw` 6226/6226, tipos DESCONOCIDO **0**, `lmsg.t` 6179/6226, incluidas=6226,
      excluidas=0, errores=0, **conciliación OK**. Cuatro reportes generados; correo
      en dry-run; sin coordenadas ni secretos en reportes/logs.

> Nota: la **Fase 1.2** (abajo) queda **superada** por esta sección en lo relativo a
> flags (`1281`) y cliente (`crt`); el resto (catálogo `params={}`, `lmsg.t`,
> privacidad, eliminación de usuarios) sigue vigente.

## Completado (Fase 1.2 — Alineación con la guía oficial de Wialon) — supersedida en parte por 1.3

Wialon Technical Care indicó este contrato; la corrida real lo corrigió (ver 1.3):

| Tema | Guía 1.2 | Estado |
|---|---|---|
| Último reporte | `lmsg.t` | vigente |
| Tipo de hardware (`hw`) | flag `256` | vigente |
| Catálogo de tipos | `core/get_hw_types` con `params={}` | vigente |
| Cliente operativo | `crt` → `avl_resource` | **corregido a `bact` en 1.3** |
| Combinación de flags | `1281` | **corregido a `1285` en 1.3** |

- [x] Se eliminó la resolución vía usuarios (`build_user_db`, `search_users`) y la
      columna "Creador" de los reportes.
- [x] **Estado de conexión oficial (`2097152`) pendiente** (no en `_FLAGS_UNIT`): la
      clasificación DUMAX sigue basándose en `lmsg.t`. Pendientes también: campos
      personalizados (`8`), perfil (`8388608`).

## Completado (Fase 1.1 — Tipo de dispositivo y vigencia del hardware)

- [x] **Tipo de dispositivo (`Device type`)** en reportes internos, presentado en
      español como **`Tipo de dispositivo`**. Se obtiene de Wialon resolviendo
      `unit['hw']` (ID interno) contra el catálogo `core/get_hw_types`, cargado
      **una sola vez por ejecución** (sin llamadas por unidad). Si no se resuelve:
      `device_type_name = "DESCONOCIDO"` (se conserva `device_type_id` para
      diagnóstico).
- [x] **Política de vigencia del hardware** (`config/device_lifecycle.yml`, con
      `*.example.yml` de respaldo): **DUMAX** define `VIGENTE/POR_REVISAR/OBSOLETO/
      DESCONOCIDO` y la acción `CONSERVAR/REVISAR/RENOVAR/VALIDAR_MODELO`. El
      sistema **no inventa obsolescencia**: lo no clasificado queda `POR_REVISAR /
      VALIDAR_MODELO`. **Conectividad ≠ vigencia del hardware** (dimensiones
      separadas; estar offline no implica obsolescencia).
- [x] Nuevos campos del modelo: `device_type_id/name`, `device_lifecycle_status`,
      `device_recommended_action`, `device_lifecycle_reason`. `is_reincident`
      renombrado a `is_recurrent`.
- [x] Flags de unidad (revisado en Fase 1.2 → **`1281`**; ver tabla arriba). La
      posición viaja en `lmsg.pos` y se descarta en la normalización (solo se lee
      `lmsg.t`). Ninguna coordenada entra al modelo ni a los reportes.
- [x] Reportes actualizados: Excel (columnas de unidad/UID/tipo/hardware + hoja
      **Inventario Hardware**), HTML (secciones renovar / desconocidos / pendientes
      de validar), CSV (campos internos en inglés), correo dry-run (tabla limitada
      a 25), Markdown **sigue agregado** (solo conteos de vigencia; sin datos
      individuales).
- [x] **59 pruebas pasan** (36 previas + 23 nuevas: resolución de tipo, catálogo
      único, sin llamada por unidad, sin coordenadas, presencia en reportes,
      conciliación, dry-run, redacción de secretos). Pipeline mock end-to-end
      (exit 0): catálogo=4, **1** tipo DESCONOCIDO.
- [x] Aislamiento de pruebas frente al `.env` real del desarrollador (no filtra
      el token a la suite).

### Prueba real con Wialon — COMPLETADA (ver Fase 1.3)

- Realizada con token válido: 6226 unidades, clientes 6226/6226 resueltos,
  conciliación OK, cuatro reportes, dry-run, sin coordenadas. Pendiente futuro:
  añadir el estado de conexión oficial (`2097152`) como indicador complementario.

## Completado (Fase 1)

- [x] Estructura modular del paquete `dumax_fleet_health`.
- [x] Cliente Wialon solo lectura: context manager, reintentos, timeout,
      validación HTTP/JSON/errores Wialon, sin secretos en logs.
- [x] Normalización: mapas recurso/usuario, propietario, zona horaria
      `America/Mexico_City`.
- [x] Clasificación configurable por YAML (6 estados, sin números mágicos).
- [x] Exclusiones por cliente / unit_id / UID / nombre, con motivo y vencimiento.
      Lista negra Partner Ejemplo migrada.
- [x] Historial: snapshots CSV diarios + `current_state.csv`.
- [x] Comparación: nuevas incidencias, recuperadas, escaladas, reincidentes,
      nuevas y ausentes; métricas por cliente y globales.
- [x] Reportes: Excel (6 hojas, formato), HTML (Jinja2 escapado), Markdown
      agregado, CSV de incidencias.
- [x] Correo desacoplado en **dry-run** (no envía; adjunta Excel solo en real).
- [x] Workflow GitHub Actions: manual + diario 08:00 MX, pruebas, artifacts,
      step summary, permisos mínimos.
- [x] 36 pruebas unitarias (clasificación, comparación, cliente Wialon, reportes,
      escape HTML, dry-run, config). **Todas pasan.**
- [x] Documentación: README, ARCHITECTURE, MIGRATION, este archivo.
- [x] Ejecutado end-to-end en modo mock (exit 0).

## Decisiones

- **YAML como única fuente de verdad** de los umbrales (env solo override puntual).
- **dataclasses** en vez de Pydantic: dominio estable, cero dependencias extra.
- **Flags Wialon 1025** para unidades (sin posición GPS, por privacidad).
- Reportes detallados y snapshots **no se versionan** (`.gitignore`); en CI se
  publican como artifacts con retención limitada.
- `is_reincident` = nueva incidencia inmediatamente después de una recuperación
  marcada el día anterior.

## Riesgos / limitaciones conocidas

1. **Persistencia del historial en CI.** Cada corrida de Actions parte de un
   checkout limpio, por lo que `data/snapshots/` no persiste entre ejecuciones sin
   una estrategia de almacenamiento. **Localmente sí funciona.** La comparación
   día-a-día en CI requiere resolverlo (ver Fase 2). Las pruebas cubren la lógica
   de comparación con estado anterior inyectado.
2. **Mapeo estado→resumen** asume los nombres de estado por defecto (español). Si
   se renombran en `reglas.yml`, los conteos por estado en el resumen no se
   incrementan (el total sí). Documentado.
3. **No probado contra Wialon real** en este entorno (sin token). El camino real
   está cubierto por estructura y pruebas con mocks, no por una llamada en vivo.

## Pendiente / Fase 2 (propuesta)

- Persistir el historial entre corridas de CI: descargar el último snapshot como
  artifact al inicio (p. ej. `dawidd6/action-download-artifact`) o `actions/cache`,
  o una rama `data/` dedicada.
- Envío real de correo (quitar dry-run) tras validar SMTP en un entorno de prueba.
- Reporte de tendencia (serie temporal de % de servicio por cliente).
- Alertas por umbral configurable por cliente (SLA individual).
- Publicar el Markdown agregado en el repo / Pages si se desea visibilidad.
- Empaquetado reproducible (`requirements.lock` / hashes).
