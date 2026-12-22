# CONTEXT.md — Memoria de trabajo de Buffett Lens

> **Para cualquier IA (o persona) que continúe este proyecto: lee este archivo primero.**
> Última actualización: 2026-12-22. Si haces cambios importantes, actualiza este archivo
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

## 0. Retomar el trabajo en 5 minutos

1. `git status` y `git log --oneline | head`: todo está en `main`; remoto `origin` = https://github.com/bluecold/BuffettTools (**público**: nada privado en los commits).
2. `python tests\test_engine_logic.py` → debe acabar en «OK todos los tests (45/45)».
3. Lee §1 (estado), §9 (trampas de los datos), §12 (pendientes) y §13 (cómo hacer un cambio). El resto es consulta.
4. **Lo siguiente:** elegir en §12 (IFRS y alertas contables ya están hechos, §11.19-21).

**Cómo trabaja el usuario:** habla español, suele pedir «continúa con tu sugerencia» y espera que se avance sin
muchas preguntas, con comprobaciones reales y un resumen final claro, incluido lo que no se ha podido verificar.
Hasta ahora cada mejora se ha hecho en su rama y se ha fusionado en `main` al terminar.

## 1. Estado actual (verificado el 2026-12-22)

- La app **funciona de extremo a extremo**: servidor web, escaneo real SEC+Yahoo, UI, CLI y 45 tests.
- Versiones: `metrics.METRICS_VERSION = 10`, `scoring.METHOD_VERSION = 7`.
- Último escaneo (`data/last_scan.json`, S&P 500, 503 empresas, 0 errores, 2026-12-22 12:08):

  | Excelente | Interesante | Observar | Poco atractivo | Descartar | Too hard |
  |---|---|---|---|---|---|
  | 17 | 59 | 359 | 41 | 22 | 5 |

  38 tienen datos incompletos (⚠). Las 17 «excelentes», por nota: LULU, DECK, CF, IT, ADBE, BKNG, PYPL, ACN,
  ZTS, AOS, CTSH, CMCSA, DVA, HON, INTU, UNH, PNR. Es el resultado de un filtro, no una recomendación.
- Fichas, comparador, memo y ancho de móvil (390 px) **revisados en Chrome** el 2026-12-22 (§11.17).
- `data/history/scan_2026-12-14_antes-de-correcciones.json` es el escaneo original y no es comparable:
  BKNG, EOG, APA y otras encabezaban la lista por errores de datos (§11.10).
- Git local desde el 2026-12-22. No se versionan `data/cache/`, `data/raw/`, `data/last_scan.json`, `data/history/`
  ni `data/watchlist.json` (lista personal).
- Python 3.10+, **sin dependencias externas**. Node solo hace falta para `tools/revisar_fichas.js`.
- No queda ningún servidor en marcha. Tras cambiar código Python hay que reiniciarlo.

## 2. Cómo ejecutar

```powershell
iniciar.bat                               # doble clic: servidor + navegador (puerto opcional)
python app.py --port 8000 [--open]        # web -> http://127.0.0.1:8000
python -m buffett scan --preset curated --min-score 55 -o salida.csv
python -m buffett scan --preset sp500 --json completo.json   # 1ª vez: varios minutos
python -m buffett scan --tickers "AAPL MSFT KO CAT"
python -m buffett analyze AAPL            # ficha + memo para IA
python -m buffett resources --kind prompt # los 127 recursos de hft.md
python tests\test_engine_logic.py         # tests
python tools\repuntuar.py --descargar    # una vez: XBRL crudo en data/raw (~210 MB)
python tools\repuntuar.py                # qué cambiaría en las 503 con el código actual (segundos, sin red)
node tools\revisar_fichas.js [TICKER]    # genera las fichas sin navegador y busca undefined/NaN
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
  sectors.py              Clasificación y métodos: banco, aseguradora, REIT, utility, cíclica, constructora (§6)
  foreign.py              Emisores extranjeros: IFRS, conversión a USD y proporción del ADR (§6)
  indicators.py           Indicadores informativos que NO puntúan: foso, dólar retenido, owner earnings, recompras (§6)
  history.py              Resúmenes de escaneos, cambios y evolución por empresa (§7)
  prompts.py              Memo por empresa (master prompt + datos) y catálogo de recursos
  resources.json          Los 127 recursos de hft.md extraídos (prompts CC0 con su texto)
  engine.py               Orquestación: universo -> paralelo SEC/precio -> score -> memo
  cli.py                  Comandos scan / analyze / resources
static/
  index.html              Estructura: escaneo, filtros, tabla, watchlist, metodología, recursos
  app.js                  Estado, fetch API, render tabla/drawer, filtros, ★ watchlist, exports
  styles.css              Tema oscuro (verde Berkshire / dorado), drawer lateral
tools/                      Repuntuar sin red y revisar fichas sin navegador (§13)
tests/test_engine_logic.py  Tests: empresas sintéticas + datos reales de la SEC (tests/fixtures/)
data/
  raw/                    XBRL crudo para tools/repuntuar.py (opcional)
  cache/                  Caché SEC/Yahoo/Wikipedia (TTL §5; borrar para forzar refresco)
  last_scan.json          Último escaneo (lo lee la web al arrancar)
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
- **Al cambiar `metrics.CONCEPTS` o la extracción, subir `metrics.METRICS_VERSION`**: la
  caché `sec_*.json` de otra versión se descarta sola (no hace falta borrarla).
- **Registrantes reorganizados** (`data_sources.PREDECESSOR_CIK`): XOM y BLK tienen un CIK
  nuevo casi sin historia; se fusionan los datos del CIK anterior. Síntoma de un caso
  nuevo: una empresa madura en «too hard» con 0-3 años.
- **Splits:** la petición a Yahoo incluye `events=split`; ver §6.

### Mapeo XBRL (`metrics.CONCEPTS`)

Solo periodos anuales: form en {10-K, 10-K/A, 20-F, 40-F} y `fp='FY'`; por año fiscal
se queda el `filed` más reciente. Campos: revenue (varias etiquetas: `Revenues`,
`RevenueFromContractWithCustomerExcludingAssessedTax`, `SalesRevenueNet`…),
grossProfit, operatingIncome, netIncome, pretaxIncome, tax, ocf, capex, sbc,
depreciation, assets, liabilities, equity, cash, ltDebt, stDebt, interestExpense,
debtTotal, debtPartial, convertibleCurrent, debtEvidence, interestIncurred (§6),
sharesDiluted (`WeightedAverageNumberOfDilutedSharesOutstanding` y fallback
`CommonStockSharesOutstanding`), sharesBasic, dividendsPaid, buybacks.
Un ejercicio solo existe si tiene ingresos, beneficio neto u OCF (si no, la fecha de portada
del 10-K creaba un «último año» vacío). DEI solo se usa para el recuento de acciones más reciente.
Si la empresa publica `Revenues` y además ingresos de contratos, manda el mayor.
**Un dato que falta es `None`, nunca 0** (única excepción: SBC, que se asume 0 y se avisa).

## 6. Metodología de scoring y valoración (el corazón)

### Ratios por año (`metrics.compute_metrics`)

Margen bruto/operativo/neto, ROE (simple y con promedio), ROA, **ROIC** ≈ EBIT·(1−t)/capital
invertido (t = tipo efectivo acotado a [0, 45 %], defecto 21 %; capital = patrimonio +
deuda − caja), EBITDA = EBIT + depreciación. Deuda total: `ltDebt + stDebt`, salvo que falten o que la cifra
única (`debtTotal`) sea > 1,5 veces mayor (ORCL, APD, DPZ…); `debtPartial` es una sola clase de deuda y se avisa.
Si no hay saldo pero sí indicios (`scoring.hidden_debt`: vencimientos, emisiones o intereses), es un hueco crítico: no puede
ser «excelente», y sin intereses actuales el balance queda en s/d. Sin indicios no se penaliza (LULU, DECK, ANET).
Sin beneficio antes de impuestos, se reconstruye como beneficio neto + impuestos. Sin amortización no hay EBITDA
(`None`). Sin `OperatingIncomeLoss`, EBIT = beneficio
antes de impuestos + intereses (`ebitDerived`), nunca el beneficio neto; deuda/EBITDA, cobertura de intereses,
deuda/patrimonio, **FCF** = OCF − capex, **owner earnings** = FCF − SBC
(retribución en acciones tratada como coste real del socio), conversión FCF/beneficio.
Sin capex no hay FCF ni owner earnings; con pérdidas no hay conversión.
Agregados robustos: medianas de los últimos 5 años **naturales**, % de años con FCF/beneficio/ingresos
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

**DCF inverso** (`implied_growth`): crecimiento a 10 años que justifica el precio con descuento del 9 %.
**Sensibilidad** (`sensitivity`): valor por acción para 5 crecimientos × 4 descuentos. Solo método general; no puntúan.

### Emisores extranjeros (`foreign.py`)

`describe()` devuelve None para un emisor normal (us-gaap, USD, 10-K), que no pasa por aquí. Para el resto:
- **Norma:** la que tenga el cierre más reciente (Toyota y Sony pasaron de us-gaap a IFRS); no se mezclan. En IFRS se resta del flujo
  operativo el pago de alquileres y los intereses clasificados en financiación. El EBITDA IFRS sigue sin restar alquileres.
- **Moneda:** la más usada, no la «traducción de cortesía» a USD. Todos los años al cambio ACTUAL de Yahoo: los ratios no varían.
- **ADR:** proporción leída de la portada del último 20-F (`data/cache/adr_<CIK>.json`) y aplicada como un split inverso. Si no es
  inequívoca, sin valoración. Trampa: la portada de TSMC no menciona sus ADS (son 5) y se resuelve con «each ADS represents».
- **Avisos** (`metrics["notes"]`): datos de hace más de 550 días o proporción desconocida son huecos críticos (sin «excelente»).
- **Huecos conocidos:** sin capex (etiquetas propias) en INFY, DEO, TM, BABA, PDD, VALE, TTE, CNQ; sin acciones en BP y TTE;
  CNI solo presenta sus cuentas en 6-K; la API aún no da 2025 de NU, TSM, PBR ni ITUB.

### Indicadores complementarios (`indicators.py`) — NO puntúan

Salen en la ficha y en el memo; `scoring.py` no los conoce. `status = None` = no aplica o sin datos, con el motivo en `note`.
- **Tendencia del foso** (2007): mediana de 3 años frente a los 4-7 anteriores en ROIC y márgenes (ROE en banca, seguros y
  utilities). Hacen falta dos medidas en el mismo sentido. No se aplica a cíclicas ni REIT.
- **Dólar retenido** (Owner's Manual): beneficio extra / beneficio no repartido, porque no hay precios de hace 10 años.
  Si retuvo < 25 % no mide nada. Un hueco en los dividendos es s/d; si no consta ninguno se supone 0 y se avisa.
- **Owner earnings con mantenimiento** ≈ min(capex, amortización). No va al DCF: contaría dos veces el crecimiento.
- **Precio de las recompras**: precio medio de 12 meses frente al rango de valor. No es el precio que pagó la empresa.
- **Alertas contables**: cobros o inventario/ingresos (media de 2 años > 1,25 × la de los 3 anteriores, +1,5 puntos y ambos años por
  encima de todos los anteriores); flujo operativo < 80 % del beneficio de 5 años; fondo de comercio ≥ 30 % del activo con ROIC < 8 %.
  Solo método general y cíclicas; no constructoras (compran suelo). Cada serie usa UNA etiqueta (`metrics.SINGLE_TAG`).

Umbrales a criterio, sin validar. `dividendsOther` va aparte de `dividendsPaid` a propósito: unirlos cambiaría la nota de
utilities y REIT que usan esas etiquetas (p. ej. CMS).

### Métodos por sector (`sectors.py`)

`classify()` usa el subsector GICS (o el SIC de la SEC si el ticker es desconocido) y da el campo `kind`:
`industrial` (incluye pagos, bolsas, brókeres de seguros y gestoras), `cyclical`, `homebuilder`, `utility`, `bank`,
`insurer`, `reit`. Los tres primeros (`industrial`, `cyclical`, `homebuilder`) forman `sectors.GENERAL`: usan FCF, ROIC y
DCF, y pueden ser «excelente». Los demás tienen método propio y nunca lo son.
`KIND_OVERRIDES` recoge gestoras con balance de aseguradora (AMP, APO, KKR) o de banco (BNY, STT, NTRS).

| Bloque | Banco / aseguradora | REIT |
|---|---|---|
| Calidad | ROE común; ROA (banco) o margen neto (aseg.) | FFO/activos, margen FFO |
| Consistencia | beneficio > 0, estabilidad del ROE, valor contable/acción al alza | FFO > 0, FFO/acción al alza |
| Balance | patrimonio/activos | deuda/EBITDA, cobertura, deuda/activos (umbrales propios) |
| Valoración | P/E y margen frente a valor contable × (ROE−g)/(r−g) | P/FFO (mediana 3 años); sin rango |
| Gestión | SBC, dilución | dividendo/FFO, SBC |
| Crecimiento | valor contable/acción, beneficio | FFO/acción |

El ROE se limita al 20 % al valorar (patrimonios reducidos por recompras), así que AXP o PGR salen
más caras de lo que muchos dirían: es prudencia deliberada. Ninguno puede ser «excelente».

### Empresas cíclicas (`kind = cyclical`, `sectors.cycle_metrics`)

Energía (salvo transporte), metales, química básica, fertilizantes, automóvil, aerolíneas,
maquinaria pesada y agrícola, semiconductores y casinos (`CYCLICAL_SUBS`), más cruceros, memorias, ALB y
LYB por ticker. Usan el método general con estos cambios:

- **Beneficio normal** = margen mediano de 10 años × ingresos normales (media de 5 años, sin superar los
  actuales). P/E, FCF yield y DCF toman **el menor** entre ese y el del último trienio: ni extrapolar un
  pico ni dar por hecha la recuperación. Crecimiento del DCF ≤ 3 %.
- Calidad, cobertura, FCF y beneficio positivos: medianas o proporciones de 10 años. Deuda frente a EBITDA de mitad de ciclo.
- Crecimiento: entre medias de 3 años de los extremos de la ventana, no de valle a pico.
- Consistencia: el peor margen neto sustituye a la volatilidad y al crecimiento de ingresos.
- **Fase**: margen operativo actual / mediana > 1,25 «alta», < 0,8 «baja». En la baja no puede ser
  «excelente»: no se distingue un valle de un deterioro permanente.
- Con menos de 7 años de datos se usa el método general y se avisa.

### Constructoras (`kind = homebuilder`, `sectors.homebuilder_metrics`)

Método de cíclicas más un contraste con toda la historia disponible (desde 2008), porque una crisis
inmobiliaria se lleva patrimonio, no solo beneficio:

- **Valoración**: se añade P/VC frente a valor contable × (ROE medio desde 2008 − g)/(r − g), con el mismo
  peso que el DCF. ROE medio y no mediana, para que la crisis cuente: el menor entre
  la media anual y el agregado (beneficio total / patrimonio total); tope del 20 %.
- **Consistencia**: el peor ROE de toda la historia sustituye al peor margen de 10 años, con peso doble.
- **Cobertura**: con el interés devengado; el activado en inventario sale por el coste de ventas.
- No puede ser «excelente» si cotiza por encima del rango contable o si su historia no llega a 2009.
- Límites: los datos XBRL empiezan en 2008 y la caída empezó antes; el suelo con opciones no se ve.

### Utilities reguladas (`kind = utility`)

Eléctricas, gas, agua y multiservicios. VST, CEG y NRG venden a precio de mercado: van como cíclicas.
El FCF negativo es inversión en red remunerada por tarifa, así que ni FCF ni ROIC puntúan.

- Calidad: ROE común (9-11 % es lo que suele autorizar el regulador) y margen operativo.
- Consistencia: beneficio > 0, estabilidad del ROE, valor contable/acción al alza.
- Balance: deuda/EBITDA (5× aceptable, 7× alerta), cobertura, deuda/capital.
- Valoración: P/E con la escala general y valor contable × (ROE−g)/(r−g) con los descuentos del DCF
  (10/9/8 %). No se rebaja la exigencia: casi todas salen caras («esperar mejor precio») a propósito.
- Gestión: dividendo/beneficio, dilución, SBC. Crecimiento: beneficio/acción entre medias de 3 años y valor contable.
- Nunca «excelente»: el riesgo regulatorio y de incendios no se ve en estos datos.

### Veredicto y puertas («too hard pile»)

Orden de evaluación (`bucket`):

1. `too_hard` si < 4 años de datos anuales fiables.
2. `excelente` («Excelente para seguir de cerca»): score ≥ 75 **y** calidad ≥ 60 **y**
   balance ≥ 50 (o `None`) **y** **valoración ≥ 45** y calidad de datos distinta de «baja» («maravilloso a precio justo», 1989:
   sin precio razonable no hay excelente aunque la empresa sea maravillosa).
3. `interesante`: score ≥ 62, calidad ≥ 50 y **valoración ≥ 45** (antes bastaba con que
   existiera, y el 59 % del S&P 500 salía destacado).
4. `observar`: score ≥ 50 (texto «esperar mejor precio» si valoración < 45).
5. `poco`: ≥ 38. Resto: `descartar`.

Motivos «too hard» adicionales (no siempre degradan el bucket, se muestran en ficha):
sector financiero, ROIC mediano < 0, sin precio. Las financieras, los REIT y las utilities que alcanzarían
«excelente» quedan en «Interesante (análisis … especial)».
Alertas de pérdida permanente (`risks`): deuda/EBITDA > 5 (REIT 8, utility 7), cobertura < 2, FCF positivo
< 60 % de años, volatilidad del margen neto > 0,10, métricas por acción no fiables (§9).

### Guardas de cordura por acción (aprendidas con datos reales, §9)

- **Unidades:** `normalize_shares` + contraste con beneficio/BPA del mismo año (`_fix_units`).
- **Splits** (`detect_splits`): el mismo periodo reexpresado en un informe posterior revela el
  factor; con él se ajusta la serie antigua. Si no hay acciones agregadas se usa el BPA
  (Alphabet). Splits posteriores al último informe: los da Yahoo
  (`pending_split_factor`), que también lista escisiones con factores raros (IP 1,118): esas se ignoran.
- **Recuento vigente** (`agg.sharesLatest`): el último 10-Q/10-K; si es anterior al último
  ejercicio se descarta (Visa: 2009). Si difiere >25-30 % del anual, calidad «baja» (fusión).
- **Calidad de datos** (`scoring.data_quality`): alta / media / baja. «Baja» = falta algo
  esencial (ingresos, beneficio, capex, EBIT, acciones); se marca con ⚠ e impide «excelente».
- **Pérdidas:** P/E y margen de seguridad puntúan 0 (no se omiten) y el crecimiento también.
- **P/E normalizado** con la mediana del beneficio neto de los últimos 3 años (no solo
  el último año, que puede tener one-offs). Si P/E < 2 → `None` (s/d) y se anulan todas las métricas por acción.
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
| `GET /api/history/<TICKER>` | Evolución de la empresa en los escaneos guardados |
| `GET /api/analyze/<TICKER>` | Análisis individual (404 si no existe en el mapa SEC) |

**Historial:** cada escaneo web completo guarda `data/history/snap_<fecha>.json` (score, veredicto, precio,
margen) y añade `changes` al resultado: cambios de veredicto, cruce del margen de seguridad y caídas de
precio ≥ 15 % frente al último escaneo en que aparecía cada empresa. **Subir `scoring.METHOD_VERSION` al
tocar pesos, umbrales o métodos**: así la UI avisa de que el cambio puede deberse al método.

**Puerto ocupado:** en Windows dos servidores podían compartir puerto y responder el antiguo; ahora
`app.py` falla al arrancar o, si ya hay un Buffett Lens, lo indica (y `--open` abre el navegador).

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

- **V (Visa):** la SEC no da un recuento de acciones utilizable (el único DEI es de 2009, una trampa): valoración
  s/d, 93,2 puntos y «observar». Como la tabla ordena por nota, sale arriba sin ser «interesante» (§12).
- **BRK-B (Berkshire):** varias clases de acciones; va como aseguradora/holding, sin métricas por acción.
- **XOM y BLK:** reorganizados bajo un CIK nuevo; resuelto con `PREDECESSOR_CIK` (el
  1547064 que se citaba aquí para BLK no existe: es 1364742).
- **Deuda con etiquetas poco comunes:** ORCL figuraba con 7 mil M$ y tiene 130 mil M$ (también APD, MAR, DPZ, CME).
  Resuelto con `debtTotal`/`debtPartial`. Sospecha de cualquier balance > 90 con intereses altos.
- **Deuda sin saldo** (NVR, TXT, GM, F, PCAR, ARES): solo hay indicios; se avisa. El 100 de NVR en balance sale de la
  cobertura de intereses, no de su deuda.
- **Sin capex etiquetado** (COP, CI, LLY, ADP, VLO, PSX…): usan etiquetas propias que la API de la SEC no
  expone. Se quedan sin FCF y con ⚠; se valoran solo por P/E.
- **Yahoo lista escisiones como splits** (IP 1,118; FDX 1,241; HON 0,95): `pending_split_factor` las ignora.
- **Fusiones recientes** (DVN, FITB, HBAN, OMC, WAT…): acciones nuevas con beneficio antiguo → ⚠.
- **REIT sin plusvalías etiquetadas** (SPG, VICI, PLD…): el FFO puede salir inflado; se usa la mediana de
  3 años y se avisa en la calidad de datos. El FFO no es el publicado por la empresa.
- **Aseguradoras de vida** (MET, PRU, PFG): sus cuentas separadas inflan los activos y hacen que
  patrimonio/activos parezca peor de lo que es.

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

10. **Corrección de datos y filtro (2026-12-22):** capex ausente = 0, splits, año fantasma, intereses
    desactualizados (`InterestExpenseNonoperating`), XOM/BLK, pérdidas que mejoraban la nota, EBIT =
    beneficio neto, CAGR «a 5 años» que usaba 4, medianas de 3 años con datos antiguos. Puerta de
    valoración en «interesante», indicador de calidad de datos, caché versionada, preset Berkshire
    sin BYDDY (no presenta cuentas en la SEC) y con MRSH (antes MMC). 22 tests, 8 fixtures reales.

11. **Métodos por sector y herramientas de análisis (2026-12-22):** `sectors.py`, V/MA con método general,
    DCF inverso y sensibilidad, historial con cambios y avisos de watchlist, comparador de 2-3 empresas,
    `iniciar.bat`, control de puerto ocupado. 27 tests.

12. **Empresas cíclicas (2026-12-22):** normalización a 10 años, fase del ciclo en ficha y memo; las escisiones
    de Yahoo dejan de contarse como splits. 31 tests.

13. **Utilities reguladas (2026-12-22):** método propio; la amortización ausente deja de contar como 0 en el
    EBITDA (PCG, PEG…). 34 tests.

14. **Constructoras y deuda (2026-12-22):** método propio con la crisis de 2008; deuda infravalorada corregida
    (ORCL figuraba con 7 mil M$ y tiene 130 mil M$). 36 tests.

15. **Deuda oculta (2026-12-22):** TXT deja de ser «excelente» por no poder verificar su balance; se leen
    más etiquetas (convertibles, no garantizada). 37 tests.

16. **Traspaso (2026-12-22):** este documento puesto al día y `tools/` con las dos comprobaciones rápidas que hasta
    entonces eran scripts temporales.

17. **Revisión visual (2026-12-22):** EOG, ATO, PHM, NVR, TXT, JPM, HST, comparador, memo y móvil. Tabla ordenada por
    categoría y luego nota (`BUCKET_RANK` en `app.js`; «Veredicto» es ordenable), barras de desplazamiento oscuras, tablas
    de la ficha sin recortes, cifras y unidades sin partir, historial sin filas idénticas del mismo día, y «Límites de este
    análisis» en vez de «Motivos too hard» cuando la empresa no está en esa categoría. Sin ROIC anual en bancos y aseguradoras. Si la extensión de Chrome no
    responde, comprobar que Chrome está abierto y la extensión conectada; el móvil se simula con un iframe de 390 px.

18. **Indicadores informativos (2026-12-22):** tras contrastar la app con hft.md (127 recursos idénticos) se añadieron cuatro
    ideas de las cartas que faltaban. Con los mismos precios, 0 de 503 notas cambian. Foso: 132 se ensancha, 69 se estrecha,
    146 estable, 31 mixta. Recompras: 154 por encima del valor optimista, 79 entre central y optimista, 72 por debajo del central.

19. **Emisores extranjeros (2026-12-22):** IFRS, monedas y ADR (`foreign.py`). Probado con 43 empresas; antes los us-gaap en otra
    moneda (BABA, TM) usaban la traducción de cortesía a USD y los ADR se valoraban como si fueran una acción.

20. **Alertas contables informativas (2026-12-22):** 70 de 503 empresas con alguna (fondo de comercio 37, cobros 16, inventario 12, caja 12);
    0 notas cambian. De paso, los riesgos del paso 7 vuelven a verse en su color (`.check span` lo pisaba).

21. **Filtros por indicador (2026-12-22):** cuatro desplegables (`INDICATOR_FILTERS` en `app.js`) y cuatro columnas nuevas en el CSV de la
    web. «Sin dato o no aplica» es una opción propia: «sin alertas» no incluye a las no revisadas. Corregido: con score mínimo 0 se
    ocultaban las empresas sin nota (HONA, VYLR).

22. **Guía de uso y limpieza (2026-12-22):** la guía es `<template id="guideTpl">` en `index.html` y se abre en el panel lateral con
    `openGuide(sección, ticker)`: desde el nombre de la app, el botón de la cabecera y «Cómo leer esta ficha». Sus cuatro filtros listos son
    `RECIPES` en `app.js`. **Repite umbrales de veredicto y duración de la caché: si cambian, actualízala.** Se quitó
    `data/interesantes.csv` (obsoleto) y se borraron las ramas ya fusionadas.

23. **Antigüedad de los datos (2026-12-22):** aviso sobre los resultados desde `STALE_DAYS` = 3 días (más firme desde 30), con botón que repite
    el mismo escaneo. Cuenta desde el precio más antiguo (`priceFetchedAt`), no desde `generatedAt`: un escaneo reutiliza precios de hasta 12 h.
    El resultado guarda `custom` para repetir también los tickers propios. Se comprueba en `tools/revisar_fichas.js`.

24. **Estrellas en archivo (2026-12-22):** `buffett/watchlist.py` + `/api/watchlist` guardan `data/watchlist.json` (sin versionar); antes estaban en
    `localStorage`, que se separa por puerto (el usuario usa el 8010 porque otra app ocupa el 8000). Se envían cambios `{add, remove}`, no la
    lista entera. El navegador guarda copia: si el guardado falla se avisa y lo añadido se suma en la siguiente carga; lo quitado, no.
    Un archivo dañado da error y no se sobrescribe. El POST exige `application/json` para que otra web no pueda cambiar la lista.

## 12. Pendientes y mejoras sugeridas (priorizado)

**P0 — robustez/corrección**

**P1 — valor analítico**
- [ ] Unir `dividendsOther` a `dividendsPaid` midiendo qué notas de utilities y REIT cambian.
- [ ] Límites conocidos de los métodos nuevos, por si se quiere afinar: los umbrales se fijaron con criterio y mirando
  las empresas del S&P 500, **no hay ninguna validación de que la nota prediga rentabilidad**; el ROE de las
  constructoras no recoge las pérdidas anteriores a 2008.
- [ ] Deuda publicada solo por segmentos (F, GM, TXT, PCAR…): la API de la SEC no la da; hoy se avisa y se
  impide el «excelente».
- [ ] P/E y FCF yield «owner» usando owner earnings por acción normalizados como
  métrica principal junto al P/E contable (caso ABBV).
- [ ] Señales complementarias sin romper el método: dividendos y su cobertura con
  FCF, buyback yield, Piotroski/Graham como columnas informativas (no en el score).
- [ ] Verificación de la vigencia de participaciones del preset «estilo Berkshire»
  contra el último 13F antes de presentarlo (hoy es solo un universo de estudio).

**P2 — producto/operación**
- [ ] Tests del resto de la API (mockeando red); `/api/watchlist` ya tiene.
- [ ] Considerar `Dockerfile` (python:3-alpine basta).
- [ ] Caché en SQLite si se quiere escanear el S&P 500 a diario (hoy: JSON por ticker, ok).
- [ ] Refresco programado (cron local) del `last_scan.json`.
- [ ] i18n EN/ES si se comparte fuera; hoy todo está en español a propósito.

**Que las recompras caras puntúen: medido y descartado (2026-12-22).** De las 154 que recompran sobre el valor optimista, 145 ya
tienen < 40 en valoración; no premiarlas mueve −0,6 puntos de mediana y cambia 1 categoría, y juzgaría 5 años de recompras con
el precio de uno. Haría falta el precio pagado de verdad.

**Ideas descartadas deliberadamente** (no reintroducir sin discutir): modelo LLM
dentro del screener (claves, coste, no reproducible), scraping de Yahoo fundamentals
(inestable), «precio objetivo» o recomendación compra/venta (contradice el método
y el disclaimer), y cualquier dato sin fuente citada en la ficha.

## 13. Convenciones para quien continúe

**Pasos de un cambio de datos o de método** (los que se han seguido hasta ahora):

1. Rama nueva. Mide primero con datos reales qué empresas afecta; casi todos los errores graves aparecieron así.
2. Cambia el código. Sube `METRICS_VERSION` si tocas la extracción o los ratios por año (obliga a descargar de
   nuevo: el escaneo tarda minutos) y `METHOD_VERSION` si tocas pesos, umbrales o métodos.
3. `python tools\repuntuar.py`: explica **cada** cambio antes de aceptarlo. Un salto que no se entiende suele ser un
   error de datos, no un hallazgo.
4. Añade un test que falle sin el cambio y ejecuta la suite. No hagas commit en rojo.
5. Escaneo real desde la web, `node tools\revisar_fichas.js` y mirar en pantalla.
6. Actualiza las cifras de §1, §11 y §12, haz commit y fusiona en `main`.

**Al añadir un `kind`** hay que tocar: `sectors.classify` y `KIND_LABELS`, las ramas de `scoring.py` (calidad,
consistencia, balance, valoración, crecimiento, `data_quality`, tope de veredicto), `prompts.py`, y en `app.js`
`sectorBlock`, `isGeneral`/`isCyclical` y el paso 4 de la checklist. También `CURATED_SUB` en `engine.py`.

**Comprobaciones en Windows:** usa `PYTHONUTF8=1` si la consola falla con los acentos.

- **Verificar antes de afirmar:** ejecuta tests y, si tocas datos, un escaneo real
  pequeño (`--tickers "AAPL MSFT KO JPM MCD V BRK-B"`) antes de dar por bueno un cambio.
  Estos 7 tickers cubren los casos borde conocidos (millones, multiclase, sin acciones, financieras).
- Al cambiar conceptos XBRL o agregados: **subir `METRICS_VERSION`** y
  regenerar `data/last_scan.json` con un escaneo (la web lo muestra al arrancar).

- Mantener la estructura de scoring explicable: cada sub-score debe poder decirse en
  una frase ligada a una carta/principio (están en la metodología de la UI).
- `s/d` (sin datos) siempre antes que un número inventado o extrapolado.
- La UI es español y los números van formateados es-ES; los JSON internos en inglés.
- Actualizar este archivo al cerrar cada tarea relevante (historial §11 + pendientes §12).
