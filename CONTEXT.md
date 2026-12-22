# CONTEXT.md — Memoria de trabajo de Buffett Lens

> **Para cualquier IA (o persona) que continúe este proyecto: lee este archivo primero.**
> Última actualización: 2026-12-14. Si haces cambios importantes, actualiza este archivo
> (sección 11 «Historial» y la 12 «Pendientes»).
>
> **Qué es:** aplicación web + CLI que analiza acciones de EE. UU. con la metodología de
> Warren Buffett (cartas a accionistas de Berkshire) y genera un listado de activos
> interesantes a seguir. Origen del material: https://hft.md/warren-buffett/
> **Idioma de la UI y la documentación: español.** Concepto clave de producto:
> herramienta **educativa** — nunca dice «compra/vende» ni da precios objetivo;
> dice «merece estudiarlo», «esperar mejor precio» u «observar» (como el skill
> buffett-lens de hft.md). Mantener ese principio en cualquier cambio.

---

## 1. Estado actual (verificado el 2026-12-12)

- La app **funciona de extremo a extremo**: servidor web, escaneo real SEC+Yahoo, UI, CLI y tests.
- Último escaneo precargado (`data/last_scan.json`, preset curado, 75 empresas, generado
  el 2026-12-12): 4 «excelente», 44 «interesante», 20 «observar», 4 «poco atractivo»,
  1 «descartar», 2 «too hard». Excelentes: EOG (87,8), ADBE (84,5), SLB (77,9), UNH (75,1).
  Top por score sin ser «interesante»: V (93,1, bucket «observar» porque no hay valoración
  por acción fiable — ver §9).
- Al crear este archivo el servidor quedó en segundo plano en el puerto 8000
  (`python app.py`). Puede no seguir corriendo en sesiones futuras: arranca con
  `python app.py --port 8000` y comprueba `http://127.0.0.1:8000/api/health`.
- **No es un repo git** (la carpeta no está inicializada como tal). Python 3.10+,
  **sin dependencias externas** (solo biblioteca estándar).

## 2. Cómo ejecutar

```powershell
python app.py --port 8000                 # web -> http://127.0.0.1:8000
python -m buffett scan --preset curated --min-score 55 -o salida.csv
python -m buffett scan --preset sp500 --json completo.json   # 1ª vez: varios minutos
python -m buffett scan --tickers "AAPL MSFT KO CAT"
python -m buffett analyze AAPL            # ficha + memo para IA
python -m buffett resources --kind prompt # los 127 recursos de hft.md
python tests\test_engine_logic.py         # tests
```

Primera ejecución descarga fundamentales de la SEC (se cachean, §5). Un escaneo
curado (~75) tarda unos minutos la primera vez y segundos con caché caliente.

## 3. Arquitectura

```
app.py                    Servidor http.server (ThreadingHTTPServer, 127.0.0.1)
  └─ API JSON (§7) · sirve static/ · escaneo en hilo (estado en memoria)
buffett/
  data_sources.py         SEC EDGAR + Yahoo + universo S&P 500, caché en disco (§5)
  metrics.py              XBRL -> series anuales, ratios por año y agregados 5 años (§6)
  valuation.py            DCF de owner earnings -> rango de valor intrínseco (§6)
  scoring.py              Score Buffett por bloques, veredicto, riesgos, «too hard» (§6)
  prompts.py              Memo por empresa (master prompt + datos) y catálogo de recursos
  resources.json          Los 127 recursos de hft.md extraídos (prompts CC0 con su texto)
  engine.py               Orquestación: universo -> paralelo SEC/precio -> score -> memo
  cli.py                  Comandos scan / analyze / resources
static/
  index.html              Estructura: escaneo, filtros, tabla, watchlist, metodología, recursos
  app.js                  Estado, fetch API, render tabla/drawer, filtros, ★ watchlist, exports
  styles.css              Tema oscuro (verde Berkshire / dorado), drawer lateral
tests/test_engine_logic.py  Tests unitarios con empresas sintéticas (buena y mala)
data/
  cache/                  Caché SEC/Yahoo/Wikipedia (TTL §5; borrar para forzar refresco)
  last_scan.json          Último escaneo (lo lee la web al arrancar)
  interesantes.csv        Export del último escaneo curado ≥55 hecho por CLI
```

**Flujo de datos:** `engine.scan()` resuelve el universo (preset/tickers) → por cada
ticker (ThreadPool, 6 hilos): mapa ticker→CIK (SEC) → `sec_fundamentals()` (caché en
`data/cache/sec_<TICKER>.json`, métricas ya computadas, NO el XBRL entero) +
`yahoo_price()` → `scoring.score_company()` (+ `valuation.intrinsic_range()`) →
`prompts.build_memo()` → resultado JSON ordenado por score. La web guarda el resultado
en `data/last_scan.json` y lo recarga al iniciar.

## 4. El material de hft.md (origen del proyecto)

La petición original del usuario fue: usar https://hft.md/warren-buffett/#list como base.
De ahí salieron:

- **`buffett-lens/SKILL.md`** (CC0, hft.md): la checklist de 8 pasos y los 18 principios
  con la carta de origen de cada uno. Es la especificación metodológica de `scoring.py`
  y del drawer de detalle en la UI. URL: https://hft.md/warren-buffett/buffett-lens/SKILL.md
- **Los 13 prompts** (CC0): el «master prompt» y prompts de tarea (moat check, circle of
  competence, Mr. Market, ten-year test, owner earnings, management check…). Viven en
  `resources.json` con el texto completo; la UI los muestra con botón de copia.
- **El catálogo de 127 recursos**: prompts 13, skills 9, agents 11, writings 14,
  letters 48 (1977–2024 oficiales en berkshirehathaway.com), meetings 32 (CNBC).
  Las skills/agents de GitHub están **solo enlazados** (cada uno con su licencia;
  no se copió código de terceros). Extracción: parseo del HTML público de la página
  (tarjetas `<li class="wb-card k-…">` con `data-kind/data-url/data-lic/data-by`,
  título en `<h3>`, resumen en `.wb-what`, prompt en `<pre class="wb-ptext">`).
  El script extractor fue temporal (no está en el repo); para regenerar basta
  descargar https://hft.md/warren-buffett/ y repetir ese parseo.
- **Presets de universo inspirados en la página:** `curated` (75 grandes compañías
  diversas en `engine.CURATED`), `berkshire` (peer-set estilo Berkshire en
  `engine.BERKSHIRE_STYLE`, incluye emisores extranjeros como NU/BYD que pueden
  fallar y aparecen como error, no rompen el escaneo), `sp500` (Wikipedia en vivo).
  **Ningún preset es una recomendación de compra**: son universos de estudio y el
  screener debe rechazar a la mayoría (eso es Buffett: decir «no» casi siempre).

## 5. Fuentes de datos y caché

Sin claves de API, elegido deliberadamente (ver §8):

| Dato | Fuente | Endpoint | Caché (`data/cache/`) | TTL |
|---|---|---|---|---|
| Fundamentales | SEC EDGAR XBRL Company Facts | `data.sec.gov/api/xbrl/companyfacts/CIK##########.json` | `sec_<TICKER>.json` (métricas compactas, no XBRL crudo) | 7 días |
| Mapa ticker→CIK | SEC | `sec.gov/files/company_tickers.json` | `company_tickers.json` | 30 días |
| Precio / máx-mín 52 sem / serie 1a semanal | Yahoo Finance | `query1.finance.yahoo.com/v8/finance/chart/<SYM>?range=1y&interval=1wk` | `price_<SYM>.json` | 12 h |
| Universo S&P 500 | Wikipedia | `List_of_S&P_500_companies` (tabla wikitable, parser stdlib) | `sp500.json` | 30 días |

- **Rate-limit SEC:** throttle global con lock, 0,11 s entre peticiones (≤ ~9/s; el límite SEC es 10/s). Reintentos con backoff en `_http_get`.
- **User-Agent SEC obligatorio.** Por defecto: `BuffettLens/1.0 (research educativo; contacto@example.com)`. Variable de entorno `BUFFETT_SEC_UA` para personalizarlo. No quitarlo: sin UA válido la SEC responde 403.
- Símbolos: `.` → `-` para Yahoo y SEC (BRK-B). Yahoo puede devolver 429/errores intermitentes: ante fallo de precio la empresa queda con `price=None` (score sin valoración, veredicto degradado), no se inventa precio.
- **Al cambiar `metrics.CONCEPTS` o la lógica de extracción hay que borrar `data/cache/sec_*.json`** o el escaneo reutilizará métricas viejas. Importante y fácil de olvidar.

### Mapeo XBRL (`metrics.CONCEPTS`)

Solo periodos anuales: form en {10-K, 10-K/A, 20-F, 40-F} y `fp='FY'`; por año fiscal
se queda el `filed` más reciente. Campos: revenue (varias etiquetas: `Revenues`,
`RevenueFromContractWithCustomerExcludingAssessedTax`, `SalesRevenueNet`…),
grossProfit, operatingIncome, netIncome, pretaxIncome, tax, ocf, capex, sbc,
depreciation, assets, liabilities, equity, cash, ltDebt, stDebt, interestExpense,
sharesDiluted (`WeightedAverageNumberOfDilutedSharesOutstanding` y fallback
`CommonStockSharesOutstanding`), sharesBasic, dividendsPaid, buybacks.
Fallback DEI: `EntityCommonStockSharesOutstanding` → `sharesBasic` (cubre a quienes
no etiquetan acciones en us-gaap, pero ojo a su antigüedad: §9).

## 6. Metodología de scoring y valoración (el corazón)

### Ratios por año (`metrics.compute_metrics`)

Margen bruto/operativo/neto, ROE (simple y con promedio), ROA, **ROIC** ≈ EBIT·(1−t)/capital
invertido (t = tipo efectivo acotado a [0, 45 %], defecto 21 %; capital = patrimonio +
deuda − caja), EBITDA = EBIT + depreciación, deuda/EBITDA, cobertura de intereses,
deuda/patrimonio, **FCF** = OCF − capex, **owner earnings** = FCF − SBC
(retribución en acciones tratada como coste real del socio), conversión FCF/beneficio.
Agregados robustos: medianas de los últimos 5 años, % de años con FCF/beneficio/ingresos
positivos, CAGRs de ingresos y beneficio a 5 años, `sharesCagr` (dilución/recompra).

### Sub-scores 0–100 (`scoring.scale`, interpolación por tramos) — pesos

| Bloque | Peso | Qué puntúa |
|---|---|---|
| calidadMoat | 25 % | ROIC/ROE medianos, márgenes bruto y operativo (proxy de foso, carta 2007) |
| consistenciaOwner | 20 % | FCF positivo %, conversión FCF, beneficio positivo %, crecimiento de ingresos %, volatilidad del margen neto inversa |
| valoracion | 20 % | Margen de seguridad DCF (escenario bajo) 3×, FCF yield normalizado 2×, P/E normalizado 2× |
| balance | 15 % | Deuda/EBITDA, cobertura de intereses, deuda/patrimonio |
| gestion | 10 % | SBC/ingresos (menos es mejor) y dilución/recompra de acciones (proxies honestos) |
| crecimiento | 10 % | CAGR ingresos 5a y CAGR beneficio 5a |

Si un bloque es `None` (sin datos), su peso se redistribuye entre el resto.
**Foso (proxy)** textual: ≥75 «ancho», ≥55 «estrecho», resto «débil/sin evidencia».
Es solo evidencia cuantitativa de rentabilidad persistente, no una prueba del negocio.

### Valoración (`valuation.intrinsic_range`)

DCF de owner earnings a 10 años + valor terminal, en **rango** (nunca precio objetivo):
owner earnings normalizados = mediana de los últimos 3 años; crecimiento base = CAGR
de ingresos 5a acotado a [0 %, 7 %]. Escenarios (crecimiento, descuento, % terminal):
bajo (g/2 ≤3 %, 10 %, 2 %), central (g, 9 %, 2,5 %), alto (g·1,2+1 % ≤10 %, 8 %, 3 %).
Margen de seguridad = (valor − precio)/valor, en versión conservadora y central.
Es **deliberadamente exigente**: con los múltiplos actuales la mayoría sale con margen
de seguridad negativo; eso debe leerse como «esperar mejor precio», no como bug.

### Veredicto y puertas («too hard pile»)

Orden de evaluación (`bucket`):

1. `too_hard` si < 4 años de datos anuales fiables.
2. `excelente` («Excelente para seguir de cerca»): score ≥ 75 **y** calidad ≥ 60 **y**
   balance ≥ 50 (o `None`) **y** **valoración ≥ 45** («maravilloso a precio justo», 1989:
   sin precio razonable no hay excelente aunque la empresa sea maravillosa).
3. `interesante`: score ≥ 62, calidad ≥ 50 y valoración **no** `None`.
4. `observar`: score ≥ 50 (texto «esperar mejor precio» si valoración < 45).
5. `poco`: ≥ 38. Resto: `descartar`.

Motivos «too hard» adicionales (no siempre degradan el bucket, se muestran en ficha):
sector financiero, ROIC mediano < 0, sin precio. **Sector financiero** (detecta
financial/financier/banc/insurance/seguro en el sector, EN y ES): el balance industrial
no se puntúa (`None`, peso redistribuido) porque la deuda es su materia prima; el
veredicto «excelente» se degrada a «Interesante (análisis financiero especial)».
Alertas de pérdida permanente (`risks`): deuda/EBITDA > 5, cobertura < 2, FCF positivo
< 60 % de años, volatilidad del margen neto > 0,10, métricas por acción no fiables (§9).

### Guardas de cordura por acción (aprendidas con datos reales, §9)

- **Acciones en millones:** hay emisores que reportan en miles/millones en XBRL
  (McDonald's: 716,4 = millones). Normalización: mientras `shares < 1_000_000`, ×1000.
- **Acciones solo de años recientes:** el fallback busca solo en las últimas 3 filas;
  un dato DEI de 2009 tras splits/recompras daría EPS absurdos.
- **P/E normalizado** con la mediana del beneficio neto de los últimos 3 años (no solo
  el último año, que puede tener one-offs). Si P/E ∉ [2, 1000] → `None` (s/d).
- FCF yield con |valor| > 100 % → `None`. Valor DCF bajo > 25× el precio → rango no
  fiable (`valid=False`). Si algo se descarta así: `perShareUnreliable=True`, nota en
  `risks`, y `marketCapApprox=None` en el resultado.
- Sin recuento de acciones en 3 años → valoración por acción s/d (ej. Visa hoy).
  En ese caso el score se renormaliza sin el bloque valoración, pero el veredicto
  **no puede** ser «interesante» ni «excelente» (puerta de valoración) → «observar».

## 7. API y CLI

### API (`app.py`, JSON; el estado del escaneo vive en memoria + `data/last_scan.json`)

| Endpoint | Descripción |
|---|---|
| `GET /` `/app.js` `/styles.css` | UI |
| `GET /api/health` | `{"ok": true}` |
| `GET /api/resources` | Contenido de `buffett/resources.json` (127 recursos) |
| `POST /api/scan/start` `{preset, tickers}` | Inicia escaneo en hilo; si ya hay uno, responde `started:false` |
| `POST /api/scan/cancel` | Solicita cancelación cooperativa del escaneo en curso |
| `GET /api/scan/status` | `{running, done, total, current, error}` (la UI hace polling cada 1,5 s) |
| `GET /api/scan/result` | Último resultado o el de `data/last_scan.json` |
| `GET /api/analyze/<TICKER>` | Análisis individual (404 si no existe en el mapa SEC) |

### CLI (`python -m buffett …`)

- `scan --preset curated|sp500|berkshire --tickers "…"` (tickers sustituye al preset)
  `--min-score N --limit N -o CSV --json JSON`
- `analyze <TICKER>` — ficha + memo imprimible por consola
- `resources [--kind prompt|skill|agent|letter|meeting|writing]`

## 8. Decisiones de diseño (y por qué)

1. **Solo biblioteca estándar de Python.** Cero dependencias: funciona en cualquier
   máquina con Python 3.10+, sin venv ni conflictos (yfinance/pandas se descartaron:
   frágiles y no aportaban frente a SEC+Yahoo directos). Coste asumido: parsers y
   HTTP escritos a mano (~150 líneas) — estables y suficientes.
2. **SEC EDGAR como fuente de fundamentales** (autoritativa, gratuita, sin clave)
   frente a Yahoo fundamentals (inestable/no oficial). Yahoo solo para precio/serie.
3. **Métricas compactas en caché**, no XBRL crudo: `companyfacts` de Apple son ~4 MB;
   guardar el agregado por empresa hace la caché pequeña y el arranque rápido.
4. **Servidor local de un usuario** (`http.server` en 127.0.0.1): sin auth, sin BD.
   El estado del escaneo es un dict en memoria protegido por lock + persistencia a
   `data/last_scan.json`. La watchlist del usuario vive en `localStorage`
   (`buffett_watchlist`, array de tickers) — simple y privada; exportable a .md.
5. **Scoring por proxies transparentes** en vez de un modelo LLM: reproducible,
   explicable carta a carta, sin claves de API. El LLM entra solo si el usuario
   pega el memo generado en su IA (master prompt de hft.md con datos reales).
   El memo sigue las reglas del skill: nunca «compra/vende», nunca precio objetivo,
   terminar con «qué sabemos / qué no sabemos / veredicto / siguiente pregunta».
6. **«Demasiado difícil» como salida de primera clase** (too hard pile): ante datos
   insuficientes, instrumentos exóticos o sectores no comparables, la app lo dice
   en vez de forzar un número. Es fiel a Buffett y evita falsa precisión.
7. **UI en español**, vanilla JS sin framework (sin build). Drawer lateral con la
   checklist de 8 pasos respondida «con evidencia» (extraída de los agregados),
   barra de rango de valor vs precio, tabla de 10 años y textarea del memo copiable.

## 9. Problemas conocidos y casos reales que ya mordieron

- **V (Visa):** no hay recuento de acciones us-gaap utilizable en los últimos 3 años
  (el único DEI es de 2009: 470 M pre-split, un dato trampa). Hoy: valoración s/d,
  score 93,1 pero bucket «observar». En la tabla ordena primero por score aunque no
  sea «interesante» — posible mejora UX (§12).
- **BRK-B (Berkshire):** multiclase A/B; cualquier recuento de acciones de una sola
  clase frente al precio de la B produce per-share absurdos. Las guardas lo anulan
  (P/E y FCF yield s/d) y la capitalización aproximada se oculta. Correcto, pero el
  score mezcla un conglomerado/aseguradora con ratios industriales (mitigado por el
  trato «financiero especial»).
- **BLK (BlackRock):** bajo su CIK actual (2012383) la SEC solo guarda ~2 años
  anuales (reorganización societaria). Queda en «too hard» por datos escasos aunque
  es una empresa madura. Arreglo posible: mapear al CIK predecesor (1547064).
- **ABBV:** beneficio neto deprimido 2023-2025 por cargos (LOE de Humira) → P/E
  normalizado desorbitado (627). El bloque valoración lo penaliza vía P/E pero el
  FCF yield/owner earnings cuentan la historia contraria. Leer con el 10-K.
- **McDonald's:** acciones reportadas en millones (716,4) → corregido con la
  normalización de §6. Si aparecen más casos raros, mirar primero el orden de
  magnitud de `sharesUsed` y el EPS implícito.
- **JPM y financieras:** el FCF de un banco puede salir negativo por volatilidad del
  OCF (JPM: −7 %). Se muestra tal cual con la etiqueta de análisis especial; no se
  debe comparar su FCF yield con el de una industrial.
- **Yahoo** es una API no oficial: puede cambiar o aplicar rate-limiting sin aviso.
  Síntoma: precios `None` en empresas válidas (el resto del análisis sigue, degradado).
- **Wikipedia** para el universo S&P 500: si cambia la tabla, `sp500_universe()`
  lanza error y el preset `sp500` falla (el curado no depende de Wikipedia).
- **Consola Windows:** los caracteres españoles pueden salir con mojibake (cp1252)
  al imprimir por terminal; los archivos se escriben siempre en UTF-8. Cosmético.
- **Coste de la primera pasada S&P 500:** ~500 descargas `companyfacts` (algunas de
  varios MB) a ≤9 req/s → varios minutos. Con la caché posterior son segundos.
  No subir concurrencia SEC por encima del throttle sin medir.

## 10. Frontend (`static/`)

- Secciones de `index.html`: 1) escanear (preset o tickers + barra de progreso),
  2) estadísticas + filtros + tabla, 3) watchlist ★, metodología (panel plegable
  carta a carta), 4) biblioteca de 127 recursos con buscador y chips por tipo.
- `app.js`: estado global `state` (resultados, orden, kind de recursos) y `watchlist`
  (localStorage). Funciones clave: `startScan/pollScan/loadResult`, `filtered/applyFilters`
  (ordenación por columnas: ticker, precio, score, ROIC, FCF yield, P/E, margen),
  `openDetail` (drawer con `checklist(r)`, `valBar(r)`, serie 10 años, memo),
  `renderWatch`, exports CSV (filtrados) y watchlist .md, `loadResources`.
- Formato numérico es-ES (`fmt`, `pct`, `moneyB` → «12,3 mil M$»). Todo texto de la
  UI pasa por `esc()` (anti-XSS) al inyectar en el DOM.
- El drawer de detalle reproduce la checklist de 8 pasos con la evidencia numérica
  de esa empresa; el paso 2 («cómo gana dinero») y el 5 (franqueza) se derivan a
  leer el 10-K, deliberadamente: el screener no inventa narrativa de negocio.

## 11. Historial de tareas realizadas

1. **Análisis de la página origen** (hft.md/warren-buffett): se descargaron la página
   completa y el `SKILL.md` de buffett-lens; se identificaron los 127 recursos y los
   prompts embebidos en `<pre class="wb-ptext">`.
2. **Sondas de datos** (antes de escribir código): SEC companyfacts y companyconcept
   OK (con UA y sin `Accept-Encoding: gzip` manual — la cabecera gzip rompía el decode
   en urllib), mapa de tickers OK, Yahoo chart OK (query1), Stooq bloqueado (JS),
   Nasdaq API 403. Decisión: SEC + Yahoo (§8.1–8.2).
3. **Catálogo `resources.json`**: script de extracción (temporal, fuera del repo)
   desde el HTML público; verificado 127 ítems = 13+9+11+14+48+32 y master prompt
   completo (3029 caracteres).
4. **Motor**: `metrics` (conceptos XBRL con candidatos por campo), `valuation`
   (DCF owner earnings en rango), `scoring` (6 bloques ponderados, veredicto con
   puertas, guardas por acción), `data_sources` (cachés con TTL, throttle SEC),
   `engine` (presets, escaneo paralelo con progreso/cancelación), `prompts`
   (memo con datos reales formateados en español, s/d cuando falta).
5. **Web + CLI**: servidor stdlib con escaneo en segundo plano y polling, tabla
   filtrable/ordenable, drawer de detalle, watchlist ★ persistente, exports
   CSV/Markdown, biblioteca de recursos; CLI `scan/analyze/resources`.
6. **Verificación real**: `analyze AAPL` (score 73,7; calidad 94,7, valoración 17,3
   con P/E ~38 — comportamiento Buffett esperado ante precio alto), escaneo de
   6 tickers vía API (MSFT/AAPL/NVDA/KO/CAT/JPM) y escaneo curado completo ×75.
7. **Bugs corregidos durante la primera pasada con datos reales** (no reintroducir):
   - Paréntesis sin cerrar en `scoring.py` (riesgos y sector financiero) → SyntaxError.
   - Detección de financieras solo en inglés («financial») → no detectaba «Financiero»
     en español; ahora busca financial/financier/banc/insurance/seguro.
   - «Excelente» concedido a MSFT con margen de seguridad −301 % → añadida la puerta
     de valoración ≥ 45 y la de «interesante» exige valoración no `None`.
   - McDonald's: acciones en millones → normalización ×1000 (§6).
   - Visa: fallback de acciones rescataba el DEI de 2009 → ventana de últimos 3 años
     y concepto `CommonStockSharesOutstanding` como candidato adicional.
   - BRK-B: per-share absurdos por multiclase → guardas de cordura + ocultar
     capitalización (§6, §9).
   - Un proceso servidor huérfano quedó escuchando en el puerto 8000 sirviendo un
     escaneo viejo en memoria; se mató por `Get-NetTCPConnection -LocalPort 8000`
     y se verificó que `/api/scan/result` devolvía los 75 del último escaneo.
8. **Documentación**: `README.md` para el usuario (uso, metodología resumida) y este
   `CONTEXT.md` para continuar el trabajo.
9. **Auditoría completa y correcciones (2026-12-14):**
   - `metrics.py`: `_annual_series` ahora filtra duración anual (300–400 días) y usa el año
     de `end` (con ajuste 52/53 semanas en primeros días de enero) para evitar que trimestres
     Q4 o comparativos pisen datos anuales; eliminados duplicados en `CONCEPTS`; `normalize_shares`
     centralizado (corrige `sharesCagr` en MCD y empresas >1.000M reportando en millones);
     `equity <= 0` y `ebitda <= 0` ya no generan ratios negativos premiados por `scale()`;
     `revenueGrowth` y `roeAvg` exigen años contiguos.
   - `valuation.py`: eliminado el fallback a años positivos antiguos cuando los últimos 3 años
     tienen *owner earnings* ≤ 0.
   - `scoring.py`: corregido `interestCoverageMedian5 == 0` (truthiness bug), penalización
     explícita de EBITDA mediano negativo con deuda activa, mediana estándar en P/E.
   - `data_sources.py` / `engine.py` / `app.py` / `cli.py`: `setdefault` en `ticker_map()`
     (corrige colisión `XOM`), caché en memoria para `ticker_map()` y `load_resources()`,
     escrituras atómicas thread-safe, throttle en reintentos SEC sin reintentar 4xx,
     `analyze_ticker()` con enriquecimiento de sector (detecta financieras en análisis
     individual), `POST /api/scan/cancel` + cancelación de futuros pendientes, `priceChange52w`
     calculado, `BERKSHIRE_STYLE` corregido (`GL`, `MMC`, `BYDDY`), CLI `--min-score` ahora
     filtra también el CSV.
   - `static/`: separado `fetchResources`/`renderResources` (sin re-fetch al teclear),
     contadores dinámicos, botón cancelar escaneo, análisis rápido de ticker individual,
     panel de errores del escaneo, enlace SEC por CIK, formato `es-ES` en scores, `esc()` en
     `tooHardReasons`, accesibilidad del drawer (`role="dialog"`, `aria-hidden`, foco, teclado
     en filas), cabeceras sticky con indicador de orden, `valbar` sin solapamientos y botón
     «Limpiar filtros».
   - `tests/test_engine_logic.py`: ampliado a 10 tests cubriendo extracción XBRL Q4/comparativos,
     patrimonio/EBITDA negativo, cobertura 0, normalización de acciones, DCF negativo y años no contiguos.

## 12. Pendientes y mejoras sugeridas (priorizado)

**P0 — robustez/corrección**
- [ ] Escanear el preset `sp500` completo una vez y el `berkshire` (NU, BYD, SNOW…
  pueden ser 20-F/ADR con símbolos Yahoo distintos): registrar fallos y mejorar la
  resolución ticker→símbolo→CIK (p. ej. BRK.B, BF.B, clases A/B).
- [ ] BLK: mapear CIK predecesor (1547064) o aceptar «too hard» documentado (§9).
- [ ] Ordenación por defecto de la tabla: quizá por bucket+score para que V (93,1
  «observar») no encabece la lista de «interesantes»; o mostrar el bucket ya ordena.
- [ ] Tests de red/datos con fixtures guardadas (un `companyfacts` recortado de una
  empresa con acciones en millones y otra multiclase) para fijar las guardas.

**P1 — valor analítico**
- [ ] Scoring sector-relativo (energía/utilities/materiales cíclicos: márgenes
  distintos; hoy se comparan contra los mismos umbrales industriales).
- [ ] P/E y FCF yield «owner» usando owner earnings por acción normalizados como
  métrica principal junto al P/E contable (caso ABBV).
- [ ] Señales complementarias sin romper el método: dividendos y su cobertura con
  FCF, buyback yield, Piotroski/Graham como columnas informativas (no en el score).
- [ ] Sensibilidad del DCF en la ficha (tabla precio vs escenarios) y comparación
  de 2–3 empresas en el drawer.
- [ ] Alertas de watchlist: avisar cuando un activo seguido cruza a margen de
  seguridad > 0 (al re-escanear) — se puede hacer en cliente comparando el nuevo
  `last_scan` con la watchlist guardada.
- [ ] Verificación de la vigencia de participaciones del preset «estilo Berkshire»
  contra el último 13F antes de presentarlo (hoy es solo un universo de estudio).

**P2 — producto/operación**
- [ ] Tests de `metrics.extract_years` con fixtures y de la API (mockeando red).
- [ ] Inicializar git y subir el proyecto; considerar `Dockerfile` (python:3-alpine basta).
- [ ] Caché en SQLite si se quiere escanear el S&P 500 a diario (hoy: JSON por ticker, ok).
- [ ] Refresco programado (cron local) del `last_scan.json` y expiración visible de datos.
- [ ] i18n EN/ES si se comparte fuera; hoy todo está en español a propósito.

**Ideas descartadas deliberadamente** (no reintroducir sin discutir): modelo LLM
dentro del screener (claves, coste, no reproducible), scraping de Yahoo fundamentals
(inestable), «precio objetivo» o recomendación compra/venta (contradice el método
y el disclaimer), y cualquier dato sin fuente citada en la ficha.

## 13. Convenciones para quien continúe

- **Verificar antes de afirmar:** ejecuta tests y, si tocas datos, un escaneo real
  pequeño (`--tickers "AAPL MSFT KO JPM MCD V BRK-B"`) antes de dar por bueno un cambio.
  Estos 7 tickers cubren los casos borde conocidos (millones, multiclase, sin acciones, financieras).
- Al cambiar conceptos XBRL o agregados: **borrar `data/cache/sec_*.json`** y
  regenerar `data/last_scan.json` con un escaneo (la web lo muestra al arrancar).

- Mantener la estructura de scoring explicable: cada sub-score debe poder decirse en
  una frase ligada a una carta/principio (están en la metodología de la UI).
- `s/d` (sin datos) siempre antes que un número inventado o extrapolado.
- La UI es español y los números van formateados es-ES; los JSON internos en inglés.
- Actualizar este archivo al cerrar cada tarea relevante (historial §11 + pendientes §12).
