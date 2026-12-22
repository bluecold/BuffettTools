# Buffett Lens — Screener de acciones de EE. UU. estilo Warren Buffett

Aplicación web + CLI, en **Python (solo biblioteca estándar, sin dependencias)**,
construida a partir del material de [hft.md/warren-buffett](https://hft.md/warren-buffett/#list):
los 13 prompts CC0 (incluido el *master prompt*), el skill `buffett-lens` (SKILL.md, CC0)
y el catálogo de los **127 recursos** (prompts, skills y agentes de GitHub enlazados,
cartas oficiales de Berkshire 1977-2024, meetings y escritos), incluido en `buffett/resources.json`.

> Herramienta **educativa**. No es asesoramiento de inversión, no dice «compra/vende» y no está
> afiliada a Berkshire Hathaway ni a hft.md. Para la mayoría de ahorradores el propio Buffett
> recomendó un fondo índice S&P 500 de bajo coste (cartas 2013 y 2016).

## Qué hace

Escanea acciones de EE. UU. con datos reales (sin inventar cifras):

- **Fundamentales:** SEC EDGAR XBRL *Company Facts* (formularios anuales 10-K, 20-F y 40-F).
- **Precios:** Yahoo Finance (serie semanal de 1 año).
- **Universo:** S&P 500 (Wikipedia), un subconjunto curado de 75 grandes compañías,
  un peer-set «estilo Berkshire» o tus propios tickers.

Para cada empresa calcula la **checklist de 8 pasos de buffett-lens** con proxies cuantitativos:

| Paso (carta) | Proxy en la app |
|---|---|
| 1. Círculo de competencia (1996) | Veredicto *too hard* con menos de 4 años de datos; aviso en la ficha si el ROIC es negativo o es financiera |
| 2. Cómo gana dinero | Márgenes bruto/operativo/neto (mediana 5 años) |
| 3. Foso (2007) | ROIC/ROE persistentes + márgenes estables → «foso (proxy)» |
| 4. Deuda sensata · owner earnings | Deuda/EBITDA, cobertura de intereses; FCF y *owner earnings* = flujo operativo − capex − SBC |
| 5. Dirección | SBC/ingresos y dilución/recompra de acciones |
| 6. Valor intrínseco + margen de seguridad | DCF de owner earnings a 10 años en **rango** (3 escenarios, descuento 10/9/8 %) vs. precio |
| 7. Pérdida permanente (2002) | Alertas: apalancamiento, cobertura débil, FCF inconsistente, beneficio volátil |
| 8. Test de los 10 años | Consistencia 5-10 años (FCF+, beneficio+, ingresos+) |

**Score Buffett 0-100** = calidad/foso 25 % · consistencia 20 % · valoración 20 % · balance 15 % · gestión 10 % · crecimiento 10 %.
«Interesante» y «Excelente» exigen además una valoración ≥ 45/100; por debajo, el veredicto es «esperar mejor precio».
Si faltan datos esenciales (capex, resultado operativo, acciones…) la empresa se marca con ⚠ y no puede ser «Excelente».
Veredictos: *Excelente para seguir de cerca · Interesante para seguir · Observar · Poco atractivo · Descartar · Demasiado difícil*.
El producto principal es el **listado de activos interesantes a seguir** (filtrable y exportable),
con tu **watchlist** (★, en `data/watchlist.json`, que no se sube a Git) y un **memo por empresa** listo para pegar en ChatGPT/Claude/Gemini
(master prompt de hft.md + los datos reales de esa empresa).

**Métodos por sector.** Los ratios industriales no describen a todos los negocios:

- **Bancos, crédito y brókeres:** ROE, ROA, patrimonio/activos, valor contable por acción y P/VC justificado por el ROE.
- **Aseguradoras y holdings:** igual, con margen neto en lugar de ROA.
- **Utilities reguladas:** ROE, valor contable, dividendo/beneficio y deuda con umbrales propios; su FCF negativo
  (inversión en red) no penaliza.
- **REIT:** FFO aproximado (beneficio + amortización − plusvalías), P/FFO, dividendo/FFO y deuda.
- **Cíclicas** (energía, metales, automóvil, constructoras, semiconductores…): método general, pero con el beneficio
  de mitad de un ciclo de 10 años, para que no parezcan baratas en el pico. Las constructoras se contrastan
  además con el valor contable y su ROE medio desde 2008.
- **Resto** (incluidos V, MA, bolsas, brókeres de seguros y gestoras): método general con DCF.

Los de bancos, aseguradoras, utilities y REIT son aproximaciones y no pueden dar «Excelente»: los créditos, las reservas, los inmuebles y el regulador no se ven en estos datos.

**Indicadores complementarios.** Se ven en la ficha y en el memo, y se puede filtrar por la mayoría. No cambian la nota:

- **Tendencia del foso:** si la rentabilidad y los márgenes recientes mejoran o empeoran.
- **Dólar retenido:** beneficio nuevo por cada dólar no repartido.
- **Owner earnings:** restando toda la inversión o solo la de mantenimiento.
- **Precio de las recompras:** frente al rango de valor estimado.
- **Alertas contables:** cobros o inventario que crecen más que las ventas, beneficio que no llega a caja, o mucho fondo
  de comercio con poca rentabilidad.

**Empresas extranjeras.** Admite cuentas en IFRS y en otras monedas (convertidas a dólares al cambio actual) y lee en el
informe anual cuántas acciones representa cada ADR. Si no queda claro, no da valoración. A algunas les faltan datos en la SEC, y la ficha lo avisa.

**Además:** qué crecimiento descuenta el precio (DCF inverso) y tabla de sensibilidad en cada ficha, comparador de 2-3 empresas,
cambios respecto al escaneo anterior, con tu watchlist primero, y aviso cuando los precios tienen 3 días o más.

## Uso

Requisito: Python 3.10+. Nada que instalar. Dentro de la app, pulsa **«Cómo usar la app»** (o el nombre «Buffett Lens»)
para abrir la guía: primeros pasos, veredictos, cómo leer una ficha, filtros listos, errores frecuentes y glosario.

**Lo más fácil en Windows:** doble clic en **`iniciar.bat`**. Arranca el servidor y abre el navegador; para detenerlo,
cierra la ventana. Usa el puerto 8010; para otro: `iniciar.bat 8080`.

```powershell
# Interfaz web
python app.py --port 8000
# abre http://127.0.0.1:8000

# CLI: escanear y exportar
python -m buffett scan --preset curated --min-score 55 -o interesante.csv
python -m buffett scan --preset sp500 --json completo.json      # primera vez: unos minutos
python -m buffett scan --tickers "AAPL MSFT KO CAT"

# CLI: análisis en profundidad de una acción (checklist + memo)
python -m buffett analyze AAPL

# CLI: explorar los 127 recursos de hft.md
python -m buffett resources --kind prompt
```

La primera vez se descargan los 10-K de la SEC; todo se cachea en `data/cache/`
(fundamentales 7 días, precios 12 h, universo 30 días). Borra esa carpeta para forzar refresco.
La SEC exige un *User-Agent* identificativo: por defecto se usa uno genérico;
puedes personalizarlo con la variable de entorno `BUFFETT_SEC_UA`.

## Estructura

```
iniciar.bat             Arranque con doble clic (Windows)
app.py                  Servidor web (http.server) + API JSON
static/                 Interfaz (HTML/CSS/JS vanilla, en español)
buffett/
  data_sources.py       SEC EDGAR + Yahoo + universo S&P 500 (con caché y rate-limit SEC)
  metrics.py            XBRL -> series anuales, ratios y agregados 5 años
  valuation.py          DCF de owner earnings -> rango de valor intrínseco
  scoring.py            Score Buffett por bloques + veredicto + riesgos + «too hard»
  sectors.py            Métodos de bancos, aseguradoras, cíclicas, utilities y REIT
  indicators.py         Indicadores complementarios y alertas contables (no puntúan)
  foreign.py            Emisores extranjeros: IFRS, moneda y proporción del ADR
  watchlist.py          Activos a seguir (★) en data/watchlist.json
  history.py            Historial de escaneos y cambios
  prompts.py            Memo por empresa (master prompt + datos) y catálogo de recursos
  resources.json        Los 127 recursos de hft.md (prompts CC0 incluidos, con su texto)
  engine.py             Orquestación del escaneo (paralelo, con progreso)
  cli.py                Comandos scan / analyze / resources
tools/                  Comprobaciones para desarrollo (repuntuar sin red, revisar fichas)
tests/test_engine_logic.py   Tests con empresas sintéticas y datos reales recortados (tests/fixtures/)
data/cache/             Caché local (se crea sola; último escaneo en data/last_scan.json)
data/history/           Resumen de cada escaneo hecho desde la web
```

## Tests

```powershell
python tests\test_engine_logic.py
```

## Para continuar el desarrollo

Lee **`CONTEXT.md`**: memoria completa del proyecto (arquitectura, decisiones de diseño,
metodología de scoring con pesos y umbrales exactos, fuentes y caché, casos borde ya
corregidos —McDonald's, Visa, Berkshire, BlackRock—, historial de tareas, problemas
conocidos y pendientes priorizados). Está pensado para que cualquier IA pueda retomar
el trabajo sin re-derivar nada.

## Licencias y fuentes

- Prompts y checklist de hft.md: **CC0** (declarado en la página). Este repo los incluye en `resources.json` con atribución a hft.md.
- Skills/agentes de GitHub: **solo enlazados**, cada uno conserva su licencia (MIT, GPL, Apache o «sin licencia»); no se copia su código.
- Cartas y escritos de Berkshire: enlace a berkshirehathaway.com (copyright de Berkshire; no se reproducen).
- Datos: SEC EDGAR (uso público) y Yahoo Finance.
