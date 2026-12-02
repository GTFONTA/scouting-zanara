# San Fernando, Fase 6: relectura del Código y plan de la calculadora por parcela

30/11/2026. Como en Tigre, releí el Código antes de armar la calculadora en vez de reusar la planilla del motor.
- **Código leído:** Código de Edificación y Zonificación, Ord. 3603/91, 2ª edición. Secciones 3.1 a 3.9 (zonas, retiros, alturas, torres, BPN), 3.14 a 3.17, 3.20 (premios) y 3.21 (delimitación).
- **Texto para citar:** `municipios/san_fernando/fuentes/texto/codigo_3603_91.txt`.
- **Guía del 26/11:** `GUIA_NORMATIVA.md` sigue valiendo para productos, densidad y casas por lote. Este plan agrega lo que necesita la calculadora por parcela.

## 1. Lo que cambia el cálculo

### 1.1 Premios del art. 3.20: no son iguales a los de Tigre

Valen para el FOT y la densidad de todas las zonas (3.20, art. 1º), y en conjunto suman como máximo **70%**. La densidad sube en el mismo porcentaje (3.20.4).

| Inciso | Qué premia | Cuánto | Diferencia con Tigre |
|---|---|---|---|
| a | Ancho de la parcela | 2% por metro en los primeros 10 m sobre 10 m, después 1% por metro, hasta 25% (llega con 25 m) | Tigre da 2,5% por metro y llega con 20 m |
| a, esquina | Lado mayor de la esquina | 1% por metro sobre la "longitud mínima" de la zona (C1, C2, R1, R2: 30 m; C3, R3, RR: 25 m), hasta 10% | **Premio extra** que Tigre no tiene |
| b | Separación de cada eje lateral | 3% con 4 m y 3% más por cada metro, hasta 15% por eje (llega con 8 m), 30% en total | Tigre da 12% con 4 m y 15% con 5 m |
| c | Retiro voluntario de frente **y/o fondo** | 3% por metro, hasta 15% | Tigre solo cuenta el frente |
| d | Menos FOS que el máximo | "1% por cada 1% en menos del FOS máximo", hasta 10% | Ver decisión 1 |
| e | Espacio público al frente | 0,5% por metro desde 10 m, hasta 10% | En Tigre no se usa |

- **Torre con basamento (3.20.2):** el basamento y la torre suman cada uno sus premios por retiros. A la suma se le aplican los de ancho, espacio público y FOS.
- **Lotes nuevos (unificación):** el inciso a cuenta desde el ancho mínimo de la zona.
- **Lo que hace el motor hoy:** usa un `fot_max` fijo (R2 2,25; R1 3,1; C1 3,9; R3 1,2) en lotes de al menos 2 parcelas mínimas.
- **Propuesta:** la misma calculadora que en Tigre.
  - Prueba todas las combinaciones de b, c y d con las tablas de San Fernando.
  - Respeta la altura de la zona y la planta tipo de 190 m².
  - Se queda con la combinación que da más m².

### 1.2 Altura del Código por zona

UrbaSIG casi no trae alturas; el Código sí las fija. Se cuentan con pisos de 2,80 m, como en San Isidro y Tigre:

| Zona | Altura | Niveles | Artículo |
|---|---|---|---|
| C1 entre medianeras | 15,60 m | 5 | 3.5.1.4 |
| C1 torre | 38,40 m; basamento de 7,50 m (PB + 1) sin vivienda | 13; vivienda en la torre | 3.6.1.3 d, 3.6.1.4 |
| C2 (y C2A, que el Código no trata aparte) | 14,40 m | 5 | 3.5.2.5 |
| C3 / C3A | 10,20 m | 3 | 3.5.3.4 |
| R1 entre medianeras | 14,40 m | 5 | 3.5.4.6 |
| R1 torre | 31,80 m, sin basamento, PB solo hall | 11; 10 de vivienda | 3.7.1, 3.7.1.4 |
| R2 | 11,20 m | 4 | 3.5.5.5 |
| C2B | 9,50 m | 3 | UrbaSIG |
| C4Ue multifamiliar | 9 m con PB libre para cocheras | 2 | 3.15.6, 3.15.7 |
| RR multifamiliar (≥ 3.000 m²) | 30 m | 10 | 3.5.8.13 |
| DRC | 21 m | 7 | UrbaSIG (Ord. 13.017/21 sin leer) |
| Reconquista RUM | 18 m | 6 | Ord. 5951/95 |

El aeródromo (3.8.1) sigue como señal: torres de C1 y R1, DRC y Reconquista a menos de 3 km de UE 2.

### 1.3 Envolvente: retiros de cada zona

- **Retiro de fondo:** (L − 20) / 2, **al menos 5 m y sin tope** (C1, C2, C3, R1, R2; torres de C1 y R1). Tigre corta en 15 o 20 m; aquí un lote de 60 m de fondo deja 20 m.
- **Esquina, sistema de C1** (3.5.1.7 b, también para C2 y R1):
  - Con el lado mayor de 20 m o más, en vez del fondo se deja una superficie libre equivalente sobre el vértice interno.
  - Con menos de 20 m, solo rige el FOS.
- **Retiro de frente:**

  | Zona | Retiro |
  |---|---|
  | C1 | Hasta 7 m del eje de la calle y 3 m del cordón: en una calle de 15 m o más, casi nada |
  | C2 | No hay |
  | C3 | 3 m (no hay sobre Avellaneda, Arnoldi y Sobremonte) |
  | R1 y R2 | ≥ 1 m (sin retiro sobre Constitución, en R2) |
  | C4Ue | 3,50 m sobre Libertador |
  | RR multifamiliar | 6 m |

  Más el **retiro por trama viaria** (3.3), de 1,50 a 2 m, en Alvear, 9 de Julio, Ayacucho, Constitución, Perón, 3 de Febrero, Libertador, Yrigoyen y Uruguay.
- **Laterales:** los edificios entre medianeras no tienen. Las torres de C1 y R1 piden **4 m por lado** (3.6.1.5, 3.7.1.1).
- **Torre, retiro de frente:** H/4 − D/2, con un mínimo de 2 m en C1 y 3 m en R1; D es el ancho de la calle entre líneas municipales.
  - El ancho de la calle no está en los datos: se estima por la clase de OSM, como el 12 k de Tigre, o se usa el mínimo.
  - La torre de esquina tiene fórmulas propias (3.6.1.8, 3.7.1.5): se aproxima con 4 m por lado y se avisa.

### 1.4 Predios en dos zonas: la delimitación es por frente

- **Lo que dice el Código:** no tiene una regla como la del art. 53 I de Tigre (esquina elige zona).
- **Cómo delimita:** el art. 3.21 define los corredores comerciales parcela por parcela, por manzana y "sólo frentistas a" o "excepto frentistas a" una calle. Ejemplos: C2 "frentistas a Presidente Perón"; C1 "sólo frentistas a 3 de Febrero". El lote frentista entra entero en el corredor.
- **Propuesta:**
  - **Lote frentista a la calle del corredor de su otra zona** (C1, C2, C2A, C3): el corredor en todo el lote. La capa de UrbaSIG corta los lotes a una profundidad fija.
  - **El resto:** prorrateo y "casi", como en Tigre.
- **Más adelante:** con el padrón se puede cargar el 3.21 manzana por manzana para controlar la capa de UrbaSIG, como hicimos con los sectores de la 4448. No hace falta para arrancar.

### 1.5 Unificación (englobamiento)

- **Lo que dice el Código:** no restringe la unificación. Solo pide el plano de unificación para la aprobación definitiva (Sección II). No hay un equivalente del art. 53 II de Tigre.
- **Propuesta:** englobamiento normal, como en San Isidro, no "casi". El inciso a cuenta desde el ancho mínimo de la zona.

### 1.6 Lo demás

- **Cocheras:** 3,5 m² por habitante (C1, C2, R1, R2, torres) en lotes de 12 m de frente o más y 360 m² o más (3.5.1.5, 3.7.2.4).
  - Con 30 m² por habitante son unos 12 m² de cochera por cada 100 m² construidos.
  - Pueden estar en otro predio a menos de 200 m (servidumbre).
  - **Propuesta:** se informa, no descuenta m², igual que en Tigre.
- **Densidad:** sigue el tope de 30 m²/hab (decisión del 26/11). Con el premio, la densidad sube en el mismo porcentaje: C2A pasa de 0,9 a hasta 1,53 con +70%.
- **R3, R3A y R4:** la calculadora es para el multifamiliar. Las casas por lote siguen como hoy (densidad y escalones del 3.5.6.7).
- **BPN:** casas agrupadas como hoy. La calculadora no cambia nada ahí.

## 2. Datos que hacen falta

1. **Padrón de ARBA de San Fernando:** `python tools/fase6_padron.py --partido 096 --slug san_fernando`. Son unas horas de consultas espaciadas al WFS público, como Tigre. El partido 096 es el de UrbaSIG.
2. **Calles de OpenStreetMap con su tipo:** para el ancho de la calle en el retiro de las torres.
3. **Primera corrida de San Fernando:** todavía no hubo ninguna; en la agenda va después de CABA y Tigre. Sin ella no hay contra qué comparar: la calculadora se valida con su primera corrida.

## 3. Pasos

1. Padrón y emparejamiento aviso → parcela, como en Tigre.
2. Calculadora: `src/calculadora_tigre.py` pasa a ser (hecho: `src/calculadora_pba.py`) una calculadora "provincia" con las reglas de cada municipio en su `calculadora.yaml`: tablas de premios, alturas por zona, retiros y torres.
3. Zona de la parcela con la regla de frente del punto 1.4.
4. Comparación sobre la primera corrida y, si la validás, se prende.

## 4. Decisiones de Gonzalo (30/11/2026): van las 6 propuestas

1. Premios del 3.20 lote por lote, con el inciso d por puntos de FOS.
2. Separación lateral (inciso b) solo en torres de C1 y R1 y en zonas que ya piden laterales.
3. Alturas del Código de la tabla 1.2, con C2A como C2.
4. Lote frentista a un corredor (C1, C2, C2A, C3): el corredor en todo el lote. El resto, prorrateo y "casi".
5. Englobamiento normal.
6. Padrón de ARBA bajado: 28.941 parcelas, 27.817 con frente.

## 5. Cómo quedó implementado

- **Una sola calculadora para Tigre y San Fernando:** `src/calculadora_pba.py` (antes `calculadora_tigre.py`). Las reglas de cada municipio están en `municipios/<slug>/calculadora.yaml`:
  - premios por tramos;
  - extra del lado mayor de la esquina;
  - escala del inciso b;
  - inciso d por puntos o proporcional;
  - alturas por zona;
  - torres como alternativa;
  - retiros por zona;
  - retiro por trama viaria;
  - C3 sobre Avellaneda (FOT 1,8);
  - C4Ue multifamiliar (FOT 2).
- **Torres de C1 y R1:** se prueban junto a la construcción entre medianeras y queda la que da más m².
  - C1: 12 niveles de vivienda. R1: 10. La planta baja queda sin vivienda.
  - Laterales de 4 m o más.
  - Frente H/4 − D/2, con el ancho de la calle estimado por su clase en OSM.
  - Lleva una señal para verificar el ancho real y los retiros de esquina.
- **Corredor frentista** (`parcela.corredor_frentista`): si el lote está en dos zonas y la calle a la que da cae dentro del polígono del corredor, va entero al corredor, con la alerta `corredor_frentista`.
- **Calles de OSM:** se refrescaron con su clase (`tools/municipio_pba.py san_fernando --solo-calles`).
- **Corrección que también afecta a Tigre:** en una esquina, el lado que da a la calle no es eje divisorio y ya no suma premio por separación lateral.
  - Sobre la corrida de Tigre del 29/11 cambian 36 esquinas, con 5 a 10% menos m².
  - Dos oportunidades quedan por debajo de los 1.300 m²: Federico Lacroze 700 y Federico Lacroze y Fernando Fader.
- **Prueba sobre parcelas reales del padrón:**
  - C2A sigue cortada por la densidad: con el premio pasa de 0,9 a 1,3–1,45.
  - R2 da FOT 2,2 a 2,4 con 4 niveles.
  - Las torres de R1 dan 3,4 a 3,6, y las de C1 de 4 a 5.
- **Apagado** en `municipio.yaml` hasta la primera corrida de San Fernando (`--con-parcela --con-calculadora --con-englobamiento`).

## Corrección del 02/12/2026 (aprobada por Gonzalo)

El FOS ya no sube con los premios (`art_54.fos_fijo`): el 3.20 art. 1º incrementa solo el FOT y la densidad, y el FOS es el máximo de la zona (3.5.1.2). Medido en hasta 120 parcelas de 400 a 6.000 m² por zona: C1 baja en 61 de 120 (mediana 9,5%), C2 en 116 de 120 (10,6%), C4Ue en 21 de 21 (18,5%) y R2 en 17 de 120 (3,3%); R1, C2A y C3 no cambian. En RR RUM (FOS 0,3), 12 de 31 quedan sin resultado porque no llegan a la planta tipo de 190 m²: todas de menos de 600 m² y con menos de 700 m² construibles antes.
