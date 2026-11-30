# Plan — Fase 6: verificación catastral, calculadora por parcela y ranking por producto

Pedido de Gonzalo (28/11/2026), después de la auditoría "abogado del diablo" de los hits de San Isidro. Aplica a todos los municipios.

**Estado:** borrador para revisar. No se toca código hasta que Gonzalo lo apruebe.

## 1. La tesis

- Todo lo que está publicado está a precio de mercado **según lo que el vendedor cree que tiene**. Un aviso "barato" no es una oportunidad.
- La oportunidad está en los **errores y distracciones** de quien publica:
  - el pin está mal puesto y el lote está en otra zona;
  - el vendedor cree que el lote tiene otra zonificación;
  - no conoce la normativa o la interpreta mal: premios de avenida, torre, esquina o englobamiento;
  - la superficie o el frente están mal cargados.
- El mismo error que crea una oportunidad crea un falso positivo (Juncal 200, Los Troperos 2400). Por eso **la ubicación del catastro manda siempre** sobre la del portal.
- No buscamos la rentabilidad real: eso es el análisis de factibilidad que hace Gonzalo después. Buscamos **un ranking** que ponga arriba la tierra barata en las zonas donde el producto se vende caro.

## 2. Qué cambia para Gonzalo

**Una lista por producto**, cada una ordenada por **venta USD/m² − incidencia USD/m²**, con las dos columnas visibles. Productos:

| Producto | Venta (USD/m²) | Incidencia (USD/m²) |
|---|---|---|
| Multifamiliar | departamento a estrenar en la zona | precio ÷ m² construibles en multifamiliar |
| Casas (agrupadas, housing) | casa nueva en la zona | precio ÷ m² construibles en casas |
| Lotes (con frente propio o calle interna) | lote chico en la zona | precio ÷ m² de lote vendible |

- Si un inmueble califica para dos productos, aparece en las dos listas, cada una con su análisis (Gonzalo, 28/11/2026).
- Cada hit muestra la **parcela catastral** (partida, frente y fondo reales, calles), la **zona de la parcela** y el **detalle de la calculadora**: qué premios aplican y por qué, cuál es el tope que manda y el artículo de cada regla.
- Si el aviso dice algo distinto del catastro (zona, superficie, ubicación), se marca como **"posible error del aviso"**: es la señal que buscamos.
- Se mantienen las secciones **"Grandes predios"** y **"Bajas de precio"**.
- **"Revisar a mano":** avisos sin parcela confirmada (ninguna candidata, o varias). No se descartan. Con las primeras corridas vemos cuántos son y si hay un patrón que se pueda resolver (Gonzalo, 28/11/2026).
- **Englobamientos** en su propia sección (punto 5).

## 3. Qué se borra

- **Costos de obra y margen:** `src/margin.py`, las columnas de costo y margen de `src/rentabilidad.py`, el bloque `margen:` de `config.yaml` y `tools/backtest_fase5.py`. La Fase 5 queda reemplazada en ese punto.
- **La distinción entre m² construibles y vendibles** (`fraccion_vendible`): no hace falta para ordenar.
- **La zona "más favorable a 30 m o 150 m" del pin:** se reemplaza por la zona de la parcela.
- **Los umbrales fijos de incidencia** (400/500 USD/m²) y el ratio 0,6 de loteo como definición de hit: ver la duda 1.

Se conservan: el registro de comparables (`src/registro.py`), la tabla `data/valores_venta.csv` y los comparables de lotes chicos. Son la base del mapa de valores.

## 4. El proceso para cada aviso

### 4.1 Padrón de parcelas en disco

- Se bajan una vez todas las parcelas de ARBA del municipio (WFS de IDERA: `idera:Parcela` y `idera:Lado_Catastral`). San Isidro tiene **68.195 parcelas** (partido 097). Se actualiza una vez por mes, de noche, paginado y despacio.
- Para cada parcela se calcula y se guarda:
  - superficie;
  - lados de frente, cada uno con la calle de OpenStreetMap que tiene enfrente (ARBA no trae nombres de calle);
  - esquina o pasante;
  - frente y fondo medio.
- Con esto, emparejar un aviso ya no depende de consultar a ARBA cada vez: es local, instantáneo y se hace para **todos** los avisos, no solo para los que hoy "importan".

### 4.2 Emparejamiento inverso: del aviso a la parcela

Hoy se busca la parcela a ≤ 10 m del pin (457 de 935 avisos emparejados). Si el pin está mal, no se la encuentra nunca. Se invierte:

1. **Candidatas:** parcelas con frente sobre la calle del aviso y superficie ±5% de la publicada. También grupos de hasta 3 parcelas linderas, como hoy.
2. **Altura:** si el aviso dice la altura ("al 2000", "1933"), se acota a esa cuadra. Ver la sección 7, "Altura de calle".
3. **Dimensiones:** si el aviso da frente o fondo, ±5%.
4. **Pin:** solo desempata entre las candidatas que quedan.
5. **Resultado:**
   - **confirmada:** una sola candidata;
   - **ambigua:** varias candidatas, va a "revisar a mano" con la lista de partidas;
   - **sin parcela:** ninguna candidata, va a "revisar a mano".
6. **Posible error del aviso:** la parcela confirmada queda lejos del pin, o el título dice una zona distinta de la del catastro.

### 4.3 Zona de la parcela

- Intersección del polígono de la parcela con la capa de zonas. Si toca dos zonas, se informa el porcentaje de cada una (Art. 1.2.2.7 en San Isidro).
- Con esto la vectorización del plano también se controla sola: un pin que cae en un hueco del plano ya no inventa zona.

### 4.4 Calculadora por parcela

Es el corazón del sistema. Va un archivo de reglas por municipio, y cada regla tiene:
- la **condición**, sobre la parcela y su entorno: frente, superficie, calle frentista, esquina, zona, lindero;
- el **efecto**, sobre el FOT, la altura, la densidad, las unidades o los retiros;
- el **artículo** del código.

Factores, como mínimo:
- **Premios por calle o avenida:** aplican solo si la parcela es **frentista** a esa calle según el catastro. Estar a 30 m no alcanza (corredores de Centenario, Rolón, Ader).
- **Premio de torre:** solo con las dimensiones mínimas de la parcela (en Ca1: 25 m de frente y 750 m²). Si no las cumple, se usa el FOT entre medianeras.
- **Envolvente:** FOS, retiros de frente, fondo y laterales, altura máxima y plano límite, calculados sobre el polígono real.
- **Densidad:** neta y potencial (con o sin cloaca).
- **Cocheras exigidas por unidad:** en lotes chicos suelen ser el tope real.
- **Premios por englobamiento y por superficie** (proyecto integral, Urbanización Especial).

**Salida:** m² construibles por producto, **qué tope manda** (FOT, envolvente, densidad, cocheras) y la lista de reglas aplicadas y descartadas, con su motivo.

**Validación:** San Isidro contra la pestaña "Calculadora" del Excel (`tools/calculadora_excel.ps1`), más 10 casos que Gonzalo revisa a mano. Buena parte ya existe en `src/evaluate.py` (`premio_factible`, `fos_by_setbacks`, `_caps`) y se reorganiza alrededor de la parcela.

**CABA** ya trabaja así: Ciudad 3D da la parcela y la envolvente (`src/motor_caba.py`). Solo cambia el ranking.

### 4.5 Incidencia, valor de venta e indicador

- Incidencia = precio ÷ m² construibles (o ÷ m² de lote vendible en lotes).
- Valor de venta de la zona para ese producto: la mejor fuente disponible (registro propio, informe público, localidad).
- Indicador = venta − incidencia. Ordena cada lista.

## 5. Englobamiento

1. **Detección:** dos o más avisos con parcelas confirmadas que son linderas en el padrón.
2. **Cálculo:** la calculadora corre sobre el lote unido. Se reporta solo si da **más m² construibles que la suma de los lotes por separado**: por ejemplo, porque juntos llegan al frente de torre o al mínimo para multifamiliar. Se muestra qué regla se destraba.
3. **Lindero que no está en venta** (Gonzalo, 28/11/2026: sí, con una condición). Si sumar la parcela lindera a un aviso destraba más m², se informa **solo si el lindero se le puede comprar a un solo dueño**: casa, galpón, lote, comercio o similar, nunca un edificio en propiedad horizontal. Para descartar PH, en orden:
   - avisos de departamentos o PH en esa parcela, en nuestros registros;
   - edificio de varios pisos o `building=apartments` en OpenStreetMap;
   - subparcelas de ARBA (`idera:Subparcela`; en San Isidro hay solo 910, así que no alcanza como única fuente);
   - si no hay dato: "verificar en Street View" en el checklist.

   Va como dato del hit, no como hit aparte.

## 6. Mapa de valores de venta

Se arma **muy despacio**, por producto y por municipio (Gonzalo, 28/11/2026):
- Cada semana se bajan unas pocas páginas de departamentos y casas a estrenar, y de lotes chicos, siempre después de la corrida principal.
- Se acumulan en el registro de comparables y se pasa de localidad a barrio o a radio de 500 m cuando haya al menos 5 comparables.
- Mientras tanto se usa la tabla de informes públicos por localidad. Cada hit dice de qué nivel salió su valor.

## 7. Piezas técnicas a probar antes de comprometerse

- **Altura de calle:** ARBA no trae numeración. Opciones: la API Georef del Estado (normaliza dirección y altura con ubicación interpolada), los números de puerta de OpenStreetMap o la numeración de la cuadra a partir de las esquinas. Hay que medir con los 457 avisos ya emparejados cuál acierta la cuadra.
- **Ambigüedad:** con los 457 casos ya emparejados, medir cuántas candidatas da la búsqueda por calle + superficie ±5% según el tamaño del lote. Se espera que los lotes grandes queden casi siempre únicos y los de 10 × 30 no.
- **Bajada del padrón:** tiempo y paginado del WFS para 68.195 parcelas (y para Tigre, San Fernando y Vicente López).

## 8. Pasos

1. **Padrón y emparejamiento inverso en San Isidro**, sin cambiar la corrida. Entregable: con los crudos guardados, cuántos avisos quedan confirmados, ambiguos y sin parcela, y cuántos tienen la parcela lejos del pin o en otra zona. Esa lista ya es la primera cosecha de "posibles errores del aviso".
2. **Zona por parcela.** Entregable: los hits actuales que cambian de zona.
3. **Calculadora por parcela en San Isidro**, validada contra el Excel y 10 casos de Gonzalo.
4. **Ranking por producto, sin costos.** Se borra lo de la sección 3. Se rearman el mail y la Sheet. Backtest: ranking nuevo contra hits viejos.
5. **Englobamiento**, primero entre avisos y después con linderos de un solo dueño.
6. **Decisión de Gonzalo** con el backtest y dos corridas reales a la vista.
7. **Otros municipios:** Tigre, San Fernando y Vicente López (padrón + calculadora); CABA solo cambia el ranking.

Cada paso se valida con Gonzalo antes de pasar al siguiente.

## 8 bis. Avance

**28/11/2026, paso 1, sin conectar a la corrida** (informe completo en `runs/fase6_paso1/INFORME.md`):
- `tools/fase6_padron.py` baja el padrón de ARBA (68.193 parcelas de San Isidro); `src/padron.py` empareja; `tools/fase6_emparejar.py` mide sobre una corrida guardada.
- **Parcela confirmada** (el pin y la calle coinciden) en el 51% de los avisos (56% de los de 800 m² o más). Coincide con el emparejamiento viejo en 89 de 99.
- **La dirección sola casi nunca alcanza:** sin el pin, da un solo lote en 7 de 99 casos y acierta en 4. Va como pista a revisar, no como ubicación.
- **Pines genéricos:** 7 pines repetidos en 33 avisos de calles distintas; ya no se usan como ubicación.
- **Zona real de la parcela:** de los 10 hits multifamiliares confirmados, caen 3 (Rivadavia 2121, Centenario 678 y Centenario 2000), 1 baja a casi (Juncal 200) y 1 queda dudoso (Ader 720). También cae Centenario 600: el lote del pin está sobre otra calle, en Rm1.

- **Frente y fondo del aviso (28/11):** el frente sale de los lados FRENTE de ARBA, que coinciden con los avisos. Con frente y fondo la dirección deja una mediana de 3 candidatas (6 sin frente), pero casi nunca una sola: los lotes de una misma cuadra se repiten. Cada aviso ambiguo lleva un link de Street View por candidata, para compararlo con las fotos.

**28/11/2026, paso 2, conectado a la corrida pero apagado** (`parcela.activo: false` en `config.yaml`; `--con-parcela` lo prende para una corrida). Comparación en `runs/fase6_paso2/COMPARACION.md`:
- **Parcela confirmada:** la zona sale de la parcela. Cuentan las zonas que cubren al menos el 20% del lote (`cuota_min_zona`; menos se toma como error del plano, porque los límites van por eje de calle, Art. 2.1.2). Con dos zonas o más se **prorratea** (ver "Predios en dos zonas" más abajo). Si la parcela cae en un hueco del plano, se toman las zonas a 30 m de su borde; si no hay ninguna, va a revisar. El frente sale de los lados FRENTE de ARBA y no se consulta el WFS.
- **Sin parcela confirmada:** la regla de antes, y el hit va al bloque "Sin parcela confirmada — revisar a mano", con el motivo y links de Street View de las candidatas. El asunto del mail dice "N oportunidades + M a revisar".
- **Pines genéricos** (3 calles distintas o más con el mismo pin): no se usan como ubicación ni para la consulta vieja a ARBA.
- **Deduplicación:** de un mismo lote se queda con la publicación de parcela confirmada.
- **Reproceso del 23/11:** oportunidades 35 → 13, casi 20 → 10, grandes predios 15 → 12, a revisar 3 → 28. Ningún aviso que antes era descartado pasa a ser hit.
- **Con el interruptor apagado** la corrida da exactamente lo mismo que antes: los golden tests solo cambian por las 4 columnas nuevas, que quedan vacías.

**29/11/2026, pasos 4 y 5, apagados** (rama `fase6-pasos-4-5`; informe en `runs/fase6_pasos45/INFORME.md`):
- Paso 4: `src/ranking.py` (`ranking.activo`, `--con-ranking`). Listas: multifamiliar, multifamiliar condicional, casas agrupadas y lotes, por venta − incidencia, sin costos. Dudas 1 a 3 con las propuestas de la sección 10, a validar.
- Paso 5: `src/englobamiento.py` (`englobamiento.activo`, `--con-englobamiento`). Pares de avisos linderos y el mejor lindero de un solo dueño para cada hit; PH por ARBA, OpenStreetMap y avisos (`tools/fase6_ph.py`). Premio de Ra por unificación (Art. 1.2.1.3, Hm 41 / 27,50 m; lectura corregida el 29/11, ver abajo) en la calculadora.
- Parcela mínima por radio o manzana de las hojas de zona (`data/parcelamiento_san_isidro.yaml`), con `parcela.calculadora`.
- Capa de zonas: la región gris de Almirante Brown era APP1 en el plano y APP2 en la capa; corregida. Choques capa / rótulo del plano marcados como `zona_dudosa_en_plano` (`tools/fase6_recorte_plano.py`).

**29/11/2026, decisiones de Gonzalo sobre los pasos 4 y 5 (prendidos desde la corrida del 30/11):**
- Duda 1: el mínimo de tamaño como filtro, sin umbral de incidencia; los 10 primeros de cada lista en el mail.
- Duda 2: si el pin cae en una parcela de la calle del aviso con otra superficie, se busca en esa calle, en las dos veredas (a ≤ 100 m del pin, `radio_misma_cuadra_m`), una parcela con la superficie del aviso ±5%; si hay una sola, se toma (alerta `parcela_por_superficie_en_la_cuadra`). Antes se revisa que la superficie del aviso no sea la cubierta: si lo es, el lote es la parcela del pin. Sin una sola candidata, "revisar a mano". En el 23/11: 31 parcelas más confirmadas (9 por cubierta).
- Duda 3: sí, y en un loteo con calle interna se descuenta el 30% (`productos.pct_calle`, antes 25%; también para las unidades con aprobación). Las casas con acceso común siguen con 25% (`pct_acceso_comun`).
- Multifamiliar condicional en lista aparte: aprobado.
- Premio de Ra: el primer lote es la base; 2 lotes +10%, 3 lotes +20%.
- Choques capa / rótulo del plano: revisar el armado de la capa vectorizada para eliminarlos.

**29/11/2026, noche: capa de zonas con los planos de sectores** (`tools/fase6_sectores.py`):
- Causa de los choques: 12 regiones del plano general con varios rótulos y sin línea entre ellos (zonas del mismo color: Rm1 / Rmb2 / Rm3, Ec / EH / EPR), 1.219 ha. La Fase 0 les daba a todas el rótulo de FOT más alto; franjas angostas como Rm1 radio 22 sobre Paraná se perdían y su rótulo pesaba en la región vecina. El pie del plano dice que es referencial y remite a los planos de sectores 1 a 12.
- Los planos de sectores del Boletín Extra 1173 (2019, escala 1:17.000) sí dibujan esos límites con líneas finas negras. Se georreferencian contra el plano 2022 (error ~1 m), se toman sus líneas y solo dentro de las regiones en conflicto se parte cada región; cada pedazo toma el rótulo 2022 que tiene adentro. El resto de la capa no cambia. APP queda como la corrección del 29/11 (APP1 15,1 ha, APP2 4,7 ha).
- Resultado: cambia la zona del 6,3% de las parcelas del padrón (Rm1 → Rm3 o Rmb2 sobre todo). Las 24 parcelas confirmadas con zona dudosa del 23/11 quedan bien (verificadas a ojo sobre los planos de sectores; 6 difieren de la capa de radios, que reparte por cercanía y ahí se equivoca). En el 23/11: Sargento Cabral 2100 y Beruti 2182 pasan a Rmb2 (salen del multifamiliar condicional), Verduga 1700 pierde el Rma1, alertas de zona dudosa 24 → 9.
- Capa de radios rehecha con el mismo método (30/11, `--radios`): cambia el radio del 3% de las parcelas, todos casos verificados (ID radio 7 → Rm3 radio 5 / Rm1 radio 12c, Ec radio 11 → Rb1 radio 1, Rma1 radio 4 → Rm1 radio 12b). Zona dudosa en el 23/11: 0 de 553 parcelas confirmadas.
- Ca1 / Ca1C (30/11): los planos de áreas centrales (págs. 254-257) no se georreferencian bien (escala y estilo distintos), así que se leyeron a mano: Ca1C radio 6 = Santa Fe entre Aristóbulo del Valle y Paso; radio 7 = Santa Fe entre Dardo Rocha y Jujuy; radio 8 = Centenario entre Primera Junta y Márquez; radio 9 = Centenario entre Roca y Sarandí (`data/ca1c_san_isidro.yaml`). Fuera de esos tramos el corredor es Ca1. Ca1 y Ca1C tienen la misma hoja; el radio decide la torre (Ord. 7405: sin torre en los radios 1, 2, 6 y 7).
- Pasada a la rama del lunes (fase6-san-isidro) el 30/11 a pedido de Gonzalo. Reproceso del 23/11 contra la capa anterior: Camino del Buen Ayre → revisar a mano, Sebastián Elcano 1700 → gran predio, Verduga 1700 → descartado; multifamiliar condicional 10 → 8 (Sargento Cabral 2100 y Beruti 2182 son Rmb2); zona dudosa 24 → 2.

## 9. Reglas del CLAUDE.md que cambian (cuando se apruebe)

- "Cada vía se evalúa en la zona más favorable cerca del punto (30 m / 150 m)" → zona de la parcela catastral.
- "Priorizar no perder oportunidades": sigue valiendo, pero como bloque "revisar a mano". Un hit en la lista principal exige parcela confirmada.
- Umbrales de incidencia y de ratio de loteo → ranking por producto (ver la duda 1).
- Catastro "solo para avisos donde el frente puede cambiar las unidades" → para todos los avisos.

## 10. Dudas para Gonzalo

1. **Qué entra en cada lista.** Sin umbral de incidencia, ¿mostramos los primeros N de cada producto (por ejemplo, 10), o todos los que superen un mínimo de tamaño (más de 1.300 m² construibles en multifamiliar, 4 unidades o más en casas y lotes) ordenados por el indicador? Propuesta: el mínimo de tamaño como filtro y los primeros 10 de cada producto en el mail; el resto en la Sheet.
2. **Superficie distinta.** Si hay una sola parcela sobre la calle y la altura del aviso, pero la superficie difiere más del 5%, ¿va a "revisar a mano" como "posible superficie mal cargada"? Propuesta: sí, porque es uno de los errores que buscamos.
3. **Indicador de lotes.** ¿Venta del lote chico − precio por m² de lote vendible, como en la tabla de la sección 2?

### Predios en dos zonas (leído el 28/11/2026 en el texto ordenado del C.O.U., Boletín Oficial extra 1173)
- **Art. 1.1.2.3 (FOT y FOS):** si el uso es conforme en todo el predio, el FOT es el promedio de los máximos de cada zona ponderado por la superficie. Si los usos difieren, el FOT de cada uso se calcula solo sobre la superficie donde es conforme; el resto se usa para lo que admiten las dos zonas.
- **Art. 1.2.2.7:** A) esquina: se puede tomar el uso de la zona menos restrictiva hasta 25 m de la esquina; el multifamiliar, hasta el 85% del largo sobre la zona más restrictiva y 35 m como máximo. B) lote intermedio: el uso menos restrictivo en toda el área edificable si la profundidad no pasa la mitad del largo de la manzana. D) y su reglamentación (12): los usos e indicadores de cada zona se aplican solo sobre la parte del predio en esa zona.
- **Art. 2.1.2:** los límites de zona van por eje de calle. En algunas avenidas la zona toma las dos veredas y rige para todos los lotes frentistas (esquinas hasta 25 m).
- **Cómo lo aplica el sistema (supuesto mío, falta que lo valide Gonzalo):** prorrateo estricto (1.1.2.3 + 1.2.2.7 D). Multifamiliar: FOT = Σ parte × FOT de las zonas que lo admiten; unidades = Σ ⌊unidades de la zona × parte⌋. Si con la zona más favorable en todo el lote cerraría como oportunidad o casi, va como **casi** ("multifamiliar solo si una zona rige todo el lote"), con los números de las dos lecturas (frentista a avenida por 2.1.2, o uso en todo el lote por 1.2.2.7 B). Reproceso del 23/11: 16 avisos prorrateados; oportunidades 13 → 10 (Verduga 1700 y Ader 720 pasan a casi; Tomkinson 1000, ID + DUP1, se descarta); casi 10 → 12.
- **Falta:** saber qué zona rige por el frente (2.1.2). Las franjas de avenida (Cma3, Ca1C, Cb1) aparecen cortas en el plano vectorizado, y en esos casos el lote entero podría ser de la avenida.


### Paso 3: calculadora por parcela (29/11/2026, sin commit)
- Reglas en `data/calculadora_san_isidro.yaml`, leídas del C.O.U. (`docs/COU_San_Isidro_TO2022.txt`). El módulo es `src/calculadora.py`. Calcula la huella sobre el polígono real (pulmón con la manzana armada desde el padrón, o fondo libre), la envolvente (FOS × niveles) y el tope que manda.
- `parcela.calculadora: false`: informa en la columna `calculadora` y en el mail, pero no cambia el resultado. `--con-calculadora` la prende para una corrida.
- Corrige el padrón: si ARBA marca frentes, solo cuentan esos, y no se juntan parcelas de calles distintas. Confirmadas 597 → 560; oportunidades del 23/11 10 → 7 (Juncal 200, Sáenz 2600 y Colectora 932 pasan a casi).
- Informe, hallazgos, 12 casos y supuestos en `runs/fase6_paso3/CALCULADORA.md`.
