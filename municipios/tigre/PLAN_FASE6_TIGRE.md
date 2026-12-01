# Tigre, Fase 6: relectura del código y plan de la calculadora por parcela

30/11/2026. Antes de armar la calculadora releí la normativa completa, como pediste el 29/11, en vez de reutilizar la planilla del motor:
- el Código de Zonificación (Ord. 1894/96, texto ordenado con las Ord. 1996/97 y 3344/13): arts. 1 a 77;
- las 30 planillas de indicadores de tigre.gob.ar;
- la Ord. 4448/26 de alturas, arts. 1 y 12 a 19.

Los textos están en `municipios/tigre/fuentes/texto/`, para citarlos.

Esta es la lista de lo que cambia el cálculo frente al motor de hoy, la propuesta y las decisiones que necesito.

## 1. Lo que cambia el cálculo

### 1.1 Premio del art. 54: se puede calcular lote por lote

El art. 54 del Código suma cinco incrementos del FOT. En conjunto no pueden superar el **70%**:

| Inciso | Qué premia | Cuánto |
|---|---|---|
| a | Ancho de la parcela (en esquina, el lado menor) | 2,5% por metro arriba de 10 m, hasta 25% (llega con 20 m de frente) |
| b | Edificio separado de las medianeras laterales, al menos 4 m | 3% por metro de retiro, hasta 15% por lado (30% en total) |
| c | Retiro de frente voluntario más allá del obligatorio | 3% por metro, hasta 15% |
| d | Ocupar menos que el FOS máximo | proporcional a la reducción, hasta 10% |
| e | Espacio público al frente, medido de la línea municipal al eje | 0,5% por metro arriba de 10 m, hasta 10% |

El FOS y la densidad suben en la misma proporción.

- **El motor hoy** aplica un +50% fijo (el FOT con premio de la planilla, del art. 47 de la Ley 8912) cuando el lote tiene al menos 2 parcelas mínimas. Es tu regla del 14/11/2026.
- **Lo que dice el texto:**
  - Un lote de 12 m de frente solo saca +5% por ancho, y con 12 m no le entran retiros laterales de 4 m.
  - Un lote de 30 m de frente puede sumar 25% + 30% + 15% = 70%.
  - En Tc y Tr la torre está obligada a separarse H/10 y al menos 4 m de cada lado, así que el inciso b sale prácticamente solo.
- **El tope real es la altura:** separarse de las medianeras achica la planta, y con la altura limitada por la 4448 más FOT no siempre son más m².

**Propuesta:** la calculadora prueba para cada parcela las combinaciones posibles (sin retiros, retiros de 4 y 5 m, retiro de frente extra) y se queda con la que da más m², respetando:
- el FOT con premio;
- la planta posible × los niveles de la 4448;
- la densidad con el mismo premio.

### 1.2 Altura de la 4448: depende de la parcela, no de la localidad

- **El art. 12 k es obligatorio** ("no podrá quedar sujeta a interpretación discrecional"):
  - **Distancia a avenidas o vías estructurantes:** hasta 50 m, la altura máxima del sector; entre 50 y 100 m, una intermedia; a más de 100 m, la mínima del sector.
  - **Ancho de la calle:** menos de 12 m, PB+6; de 12 a 20 m, PB+8; más de 20 m, lo que diga la zona.
- **El motor hoy** toma la altura máxima de la zona en la localidad y solo usa el 12 k cuando la zona no figura en la 4448.
- **Con la parcela de ARBA** se puede medir la distancia a la avenida y el ancho de la calle. OpenStreetMap trae el tipo de calle y casi nunca el ancho.
- **Cocheras (art. 12 e 5):** los pisos de cocheras sobre la planta baja no cuentan ni para el FOT ni para la altura.
- **Polígonos:** 54 de los 90 sectores tienen polígono. Los otros 36 siguen con la altura de la localidad y una advertencia.

### 1.3 Envolvente con los retiros de cada planilla

La planta posible es (frente − retiros laterales) × (fondo − retiro de frente − retiro de fondo), y nunca más que el FOS.

| Zona | Frente | Fondo | Lateral | Otras reglas |
|---|---|---|---|---|
| R1 | 3 m | (L − 20)/2, puede bajar a 6 m para completar el FOS | 20% del ancho, ≥ 2,50 m | multifamiliar con agua y cloaca, 12 m con PB libre (Dec. 1000/16) |
| R1u | 3 m | (L − 15)/2, hasta 5 m | 20% del ancho, ≥ 2,50 m | multifamiliar desde 600 m²; 1 vivienda cada 300 m² con agua y cloaca (Ord. 3749/20) |
| R2 | 3 m | (L − 15)/2, hasta 5 m | **25%** del ancho, ≥ 2,50 m | como R1 |
| R3 / R5 | 3 m | (L − 15)/2 | — | como R1; R5 con edificación continua |
| R4 | 3 m | (L − 15)/2, hasta 5 m | 20%, ≥ 2,50 m | multifamiliar desde 1.000 m² |
| R6 | — | (L − 15)/2, hasta 10 m | — | FOT 2,4, 1.000 hab/ha |
| RM1 / RM2 / R7 / R8 | 3 m | (L − 15)/2 | 20%, ≥ 2,50 m | RM2: PB+6 con agua y cloaca (planilla 11.4) |
| C1 a C4, C7 | — | (L − 15)/2; sin retiro de fondo en esquina | — | C2: FOT residencial 2,5 |
| Tc / Tr (torre) | 5 m | (L − 20)/2 | **H/10, ≥ 4 m** | basamento de 7 m; distancia entre torres 0,5 (H + H1)/2 |
| RP | 6 m | (L − 20)/2 | 3 m, o 6 m de un lado | hasta 600 m² rige R1 |

En todas las zonas el retiro de fondo es de al menos 3 m, y la fórmula se puede cortar en 15 m en zona residencial o en 20 m en el resto (art. 46). Una parcela de menos de 11 m de ancho no lleva retiro lateral (art. 45 f).

### 1.4 Predios en dos zonas

- **Lo que dice el código:** los arts. 53 I y 67 solo hablan de las **esquinas**. Una esquina con dos zonas puede adoptar cualquiera de las dos para toda la parcela. Para un lote que no es esquina y cae en dos zonas, el código no dice nada.
- **Propuesta:**
  - **Esquina:** la mejor de las dos zonas.
  - **No esquina:** prorrateo por superficie, como en San Isidro, y si la zona más favorable da más, va a "casi" con la advertencia.

### 1.5 Unificación de lotes (englobamiento)

- **Lo que dice la 4448 (art. 12):** en caso de unificación parcelaria, los perfiles urbanos solo se conceden si los lotes cumplen el art. 53 II. Eso exige que cada lote tenga a lo sumo el frente mínimo de la zona, que el anexado dé a la calle perpendicular y que no se una por el fondo.
- **Cómo lo leo:** el art. 53 II está escrito para extender una esquina con dos zonas, y no queda claro cuánto alcanza a un englobamiento común. El art. 16 bis 7 de la 4448 manda tomar la lectura más restrictiva.
- **Propuesta:** el englobamiento de Tigre se calcula, pero sale siempre como "casi" con la advertencia "art. 53 II / 4448 art. 12".

### 1.6 Lo demás que la calculadora tiene en cuenta

- **Cocheras:** una por unidad, dentro de la parcela (4448, art. 12 e 2). El módulo es de 12,50 m², o 22,50 m² con la circulación (art. 65). En un lote chico se verifica que entren en la planta baja o en pisos de cocheras.
- **Densidad:** dos personas por dormitorio (art. 13). El motor usa 30 m² por habitante (tu decisión del 19/11); se mantiene.
- **Lotes de 7.500 m² o más:**
  - la subdivisión necesita anteproyecto (art. 22);
  - pueden pedir urbanización especial al Concejo (art. 50).
  - Sale como dato en gran predio.
- **Parcelas chicas:** vivienda mínima de 70 m² (art. 44).
- **Cota:** para subdividir hay que rellenar hasta +3,75 IGM (art. 19). Ya está como señal de loteo.

## 2. Datos que hacen falta

1. **Padrón de ARBA de Tigre:** `python tools/fase6_padron.py --partido 057 --slug tigre`. Son unas cuantas horas de consultas espaciadas al WFS público, como la de San Isidro.
2. **Calles de OpenStreetMap con su tipo:** ya están (`--solo-calles`). Falta definir qué cuenta como "avenida o vía estructurante" para el 12 k.
3. **Sectores de la 4448 sin polígono:** 36 de 90 se pueden dibujar desde la descripción por calles del articulado, que según su art. 1 prevalece sobre la cartografía.

## 3. Pasos (los mismos de San Isidro)

1. **Padrón y emparejamiento:** aviso → parcela, con `src/padron.py`, la regla de superficie por cuadra y el control de superficie cubierta.
2. **Zona de la parcela:** con la regla de esquina del punto 1.4.
3. **Calculadora por parcela de Tigre:** `data/calculadora_tigre.yaml` con las reglas de los puntos 1.1 a 1.3 y 1.6, más la revisión fila por fila de `normativa_zonas.csv` contra las planillas (por ejemplo, RM2 y los retiros de torre).
4. **Ranking y englobamiento**, prendidos como en San Isidro.

Cada paso queda apagado detrás de su interruptor hasta que lo valides, con una comparación sobre una corrida guardada de Tigre.

## 4. Decisiones de Gonzalo (30/11/2026)

1. **Premio del art. 54:** calculadora lote por lote.
   - Inciso a: por el ancho del lote.
   - Incisos b, c y d: la combinación que da más m² vendibles, con la altura máxima de la parcela y una planta tipo de al menos 190 m² (el último piso puede ser más chico).
   - Inciso e: no se tiene en cuenta.
2. **Altura:** se aplica el art. 12 k.
3. **Lote que no es esquina en dos zonas:** prorrateo y "casi".
4. **Englobamiento:** siempre "casi".
5. **Padrón de ARBA de Tigre:** se baja.

## 5. Cómo quedó implementado

- `src/calculadora_pba.py` (desde el 30/11 común con San Fernando), con las reglas en `municipios/tigre/calculadora.yaml` y los retiros, FOT, FOS y densidad de `normativa_zonas.csv`.
- **Art. 54:** se prueban todas las combinaciones (laterales de 0, el obligatorio, 4 o 5 m de cada lado; retiro de frente extra de 0 a 5 m; huella de 0 a 10% menor que el FOS) y queda la de más m²:
  m² = mín(FOT × (1 + P) × sup., planta × niveles, densidad × (1 + P) × 30 m²/hab × sup.), con planta ≥ 190 m².
  - El premio solo corre en las zonas cuya planilla trae premios (flag `premio_ley_8912`); el resto calcula la envolvente sin premio.
  - Lectura propia del inciso d: 1% de FOT por cada 1% que se achica la huella respecto del FOS máximo.
  - Lote unificado: el inciso a cuenta desde el frente mínimo de la zona ("nuevas parcelas").
  - Tc y Tr: torre con laterales H/10 (al menos 4 m) sobre un basamento de 7 m.
- **Art. 12 k b:** la calle más ancha a la que da la parcela, por su clase de OSM.
- **Art. 12 k a:** solo donde la zona tiene varias alturas en la localidad. La altura intermedia no está definida: se toma el promedio hacia abajo. Si con la altura del sector cerraría, va a "casi" ("multifamiliar solo con la altura del sector").
- **Esquina en dos zonas:** la más favorable en todo el lote (art. 53 I). El resto se prorratea, y si con una zona en todo el lote cerraría va a "casi".
- **Englobamiento:** cada caso sale con el prefijo "CASI, unificación (art. 53 II / Ord. 4448 art. 12)".
- Prendido en `municipios/tigre/municipio.yaml` por Gonzalo el 30/11/2026, después de la comparación del punto 6. El ranking de Tigre sigue apagado.
- Los avisos sin parcela confirmada siguen con la regla de antes (+50% con 2 parcelas mínimas).
- **Altura donde no hay sector de la 4448:** R1, R2, R3a, R3c y R5 toman los 12 m con planta baja libre de la observación d de la planilla (3 niveles de vivienda); RM2, PB+6 (planilla 11.4).
- **Retiro lateral de la planilla:** es un porcentaje del ancho del lote (en una esquina, del lado menor).

## 6. Comparación sobre la corrida del 29/11/2026 4:00 (8.107 avisos)

Salida en `runs/tigre/comparacion_fase6.txt`; las dos corridas, en `runs/tigre/2026-11-29_0400_fase6_antes/` y `_calc/`.

- **Oportunidades:** pasan de 440 a 463. Entran 32 y salen 6.
  - Casi todas las que entran son lotes de 650 a 1.000 m² en R2/R3, en El Talar, General Pacheco y Don Torcuato. Antes el premio de +50% pedía 2 parcelas mínimas; ahora el lote saca 40–70% por ancho, laterales y retiro, con 3 niveles.
  - Las que salen son cambios de zona por la parcela catastral, no de la calculadora: tres caen en R1a fuera de su sector, una en I3 y dos en R2 en vez de C1/C2.
- **Parcela confirmada:** 360 avisos, y a 201 se les aplica la calculadora.
  - Los 490 sin calle son casi todos barrios cerrados y avisos del Delta.
- **Señales:**
  - 12 k a: 32 avisos.
  - Esquina en dos zonas: 23.
  - Prorrateo: 17.
  - 12 k b: 7.
- **Englobamiento:** 51 linderos y 8 pares de avisos, todos con el prefijo "CASI".

## 7. Corrección del 30/11/2026: esquinas

- **El error:** en una esquina, el lado que da a la calle no es eje divisorio. La calculadora igual le daba premio por separación lateral (inciso b), y algunas esquinas sumaban +30% con un solo lindero.
- **La corrección:** ahora ese lado queda en 0.
- **Efecto sobre la corrida del 29/11:**
  - 36 esquinas pierden entre 5 y 10% de m².
  - Las oportunidades pasan de 463 a 461: Federico Lacroze 700 y Federico Lacroze y Fernando Fader quedan por debajo de 1.300 m².
- Salida en `runs/tigre/2026-11-29_0400_fase6_esquina/`.
