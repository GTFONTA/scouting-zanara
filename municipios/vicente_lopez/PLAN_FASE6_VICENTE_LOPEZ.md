# Vicente López, Fase 6: relectura del C.O.U. y plan de la calculadora por parcela

01/12/2026. Como en Tigre y San Fernando, releí el Código antes de armar la calculadora en vez de reusar la planilla del motor.

**Estado:** Gonzalo aprobó las 9 propuestas de la sección 3 el 01/12/2026. Están implementadas (sección 4), con parcela, calculadora y englobamiento apagados hasta la primera corrida.

- **C.O.U. leído:** Ord. 14.509/00 con modificaciones hasta 2003–2006:
  - Sección 4: 4.3 indicadores, densidad y premios; 4.4 patios de manzana, retiros y alturas.
  - Sección 5.3: zonas delimitadas por acera.
  - Sección 7: zonas R1 a R4, C1 a C5, T1 a T3L.
- **Texto para citar:** `municipios/vicente_lopez/fuentes/texto/` (los 4 PDF pasados a texto).
- **Guía de normativa:** `GUIA_NORMATIVA.md` (las 8 decisiones del 30/11) sigue valiendo para productos, densidad, U13, U14 y la vivienda multifamiliar especial de R2. Este plan agrega lo que necesita la calculadora por parcela.
- **Sigue sin leer:**
  - la Sección 6 (usos);
  - las Ord. 24.138/06 (Rm1 a Rm3), 28.752/09 y 30.771/11.

  Por eso Rm1 a Rm3 y las zonas U quedan fuera de la calculadora, con la fila de la planilla como hoy.

## 1. Lo que cambia el cálculo

### 1.1 Premios del 4.3.8

Suben el FOT **y la densidad** en el mismo porcentaje, en todas las zonas, con un tope conjunto de **70%**. El tope baja a 35% si AySA niega la factibilidad cloacal (4.3.4.12 d).

| Inciso | Qué premia | Cuánto | Diferencia con San Fernando |
|---|---|---|---|
| a | Ancho de la parcela | Más de 10 m: 10%, y 3% más por metro sobre 10 m, hasta 25% (llega con 15 m). En esquina cuenta el lado menor, con la ochava | Arranca en 10%, no en 0; sin extra por el lado mayor |
| b | Separación de cada eje lateral, en toda la extensión | Más de 4 m: 10%; 4,50 m: 11%; … 6,50 m: 15%, por eje, hasta 30%. En torres, solo lo que pasa del retiro mínimo (4.4.9.3) | Escala distinta (SF: 3% con 4 m) |
| c | Retiro voluntario de frente | 3% por metro, hasta 15% | Solo frente, como Tigre |
| d | Menos FOS que el máximo | Proporcional: FOS 0,6 → 0,54 da 10%, que es el máximo | Proporcional, como Tigre (SF lo leía por puntos) |
| e | Espacio verde público lindero | 0,5% por metro desde 10 m, hasta 10% | No se usa, como en los otros |

- **Lo que hace el motor hoy** (decisión 4 del 30/11): solo el premio por ancho (×1,25) en lotes de 2 parcelas mínimas o más.
- **Con la calculadora:** prueba todas las combinaciones de b, c y d con la altura de la zona y una planta tipo mínima de 190 m², y se queda con la que da más m².
- **Dónde no rinden:** en las zonas de 3 pisos la densidad suele cortar antes que el FOT. Ahí los premios rinden por la densidad: también sube un 70%.

### 1.2 Altura: pisos fijados por el Código

El C.O.U. fija el número máximo de pisos con la planta baja incluida (4.4.11.4 y Sección 7). Es más preciso que dividir la altura por 2,80 m, que sobrestima en varias zonas:

| Zona | Altura | Pisos con PB | Altura ÷ 2,80 | Artículo |
|---|---|---|---|---|
| R1, R2, R3, C1, I1, T1 entre medianeras | 10,50 m | 3 | 3 | 7.2.x.6, 7.3.1.6, 7.4.1.6 |
| C1 sobre Mitre y Laprida, C2, R4 | 12,50 m | 4 | 4 | 7.3.1.6, 7.3.2.6, 7.2.4.6 |
| C5 | 19,50 m | 5 | 6 | 7.3.5.6 |
| C3 | 22,50 m | 7 | 8 | 7.3.3.6 |
| T2 entre medianeras | 22,50 m | 7 | 8 | 7.4.2.6 a |
| T3L | 25,50 m | 8 | 9 | 7.4.3.6 |
| T1 y T2 en torre | 45 m | 15 | — | 7.4.1.6 b, 7.4.2.7 b |

- **Planta baja libre:** cuenta como uno de los pisos. Lo dice el 7.4.2.7: "Planta Baja libre y quince (15) pisos incluyendo Planta Baja". Además, en R1, R2, R4 y T3 no da más altura (4.4.11.9). No suma pisos de vivienda.

### 1.3 Torres en T1, T1L y T2

- **T1 y T1L:** torre de 45 m (15 pisos) sin basamento, como alternativa a los 3 pisos entre medianeras.
  - Laterales de 4 m. Desde los 30 m de altura suben 0,10 m por cada metro de más: 5,50 m a 45 m, en toda la altura (7.4.1.9 b, 4.4.9.4).
  - Frente: 3 m entre medianeras; en esquina, 2 m sobre una calle y 3 m sobre la otra.
- **T2:** torre de 45 m, con dos variantes:
  - planta baja libre y 14 pisos de vivienda;
  - basamento de 7,50 m y 13 pisos.

  Lleva los mismos laterales que T1 por encima del basamento. Sin retiro de frente. El FOT residencial es 2,5.
- **Premio b en torres:** solo cuenta la separación que pasa del retiro obligatorio. Con 5,50 m de mínimo, 6 m da 14% y 6,50 m da 15%.

### 1.4 Fondo: patio de manzana (4.4.2)

Hoy el motor no lo calcula. El C.O.U. da tres casos:

- **Manzana regular** (lados opuestos iguales, ángulos de 85° a 95°, lado menor ≥ 80% del mayor): no se edifica más allá de **22,50 m + 0,25 m por cada metro que el promedio de los lados supere 50 m**, medidos desde la línea municipal.
  - Ejemplo: en una manzana de 86 m de lado, el límite queda a 31,50 m.
  - Si el promedio de los lados es menor de 50 m, no hay patio.
- **Manzana irregular:** fondo libre = (L − 20) / 2, con L el largo de la parcela.
- **En todos los casos:**
  - el retiro de fondo es de al menos 4 m;
  - las esquinas y los lotes en "L" no tienen retiro de fondo (4.4.8.2);
  - los lotes sin ningún lado mayor de 20 m no lo tienen en planta baja.

### 1.5 Zonas delimitadas por acera (5.3.1.1)

C1A, C1B, C2, C3, C5, T3L, Rm1 y Rm2 son franjas de 30 a 80 m de ancho sobre una calle. El C.O.U. dice:

- **Indicadores:** el lote frentista a la calle de la franja usa el FOT, el FOS y la densidad de esa zona en **todo el lote** (en manzanas de hasta 110 m de largo).
- **Altura y retiros:** los de la franja valen solo hasta **35 m de profundidad**. El resto del lote lleva los de la zona vecina.
- **Esquina:** si la esquina tiene menos de 35 m sobre la transversal, los lotes siguientes no son de la franja (5.3.1.2).
- **Lo que hace el motor hoy:** toma la zona que cae bajo el pin, y la franja a ≤ 30 m si su FOT es mayor.

### 1.6 Retiros de frente por zona y por calle

| Zona | Entre medianeras | Esquina | Artículo |
|---|---|---|---|
| R1, T1 | 3 m | 2 m sobre una calle, 3 m sobre la otra | 7.2.1.7, 7.4.1.7 |
| R2, R3 | 2 m | 0 sobre una calle, 2 m sobre la otra | 7.2.2.7, 7.2.3.7 |
| C1, C2, C3, C5, T2, T3L | 0, salvo en las calles de la lista | 0 | 7.3.x.7, 7.4.x.7 |

- **Calles con retiro obligatorio** (4.4.7.7 y Sección 7):
  - Av. del Libertador: 3 m entre Zufriategui y Pelliza; 4,50 m entre Pelliza y Anchorena, y en T3L entre Pelliza y Roma.
  - 3 m: Pelliza, Paraná, Roca, Ugarte, Malaver, Laprida, San Martín, Mitre (en C3) y Vélez Sarsfield (en C5).
  - Yrigoyen: 3 m en la acera NE y 6 m en la acera SO, entre Chacabuco y Maipú.
- **C5 sobre Ugarte, entre Sarmiento y Pacheco** (Ord. 18.733 y 18.875/03): sin premios. Plano límite de 19,50 m (5 pisos) en la mitad delantera y de 13,50 m (3 pisos) atrás.

## 2. Qué cambia en los números (cuentas a mano, lote típico)

| Zona y lote | Hoy (planilla) | Con la calculadora | Qué la limita |
|---|---|---|---|
| R2, 15 × 40, multifamiliar | FOT usable 0,64 (densidad 170 × 1,25) | ~0,77 | densidad con premios a + c + d (50%) |
| R3, 20 × 50 | 1,13 | ~1,35 | densidad |
| C1, 20 × 40 | 1,13 | ~1,35 | densidad; la envolvente de 3 pisos da 1,62 |
| C3, 30 × 40 | 3,13 | ~3,75 | FOT con premios a + c + d; la envolvente de 7 pisos da 3,8 |
| T3L, 30 × 40 | 3,13 | ~3,6 | densidad 800 con premios |
| T1, 30 × 50, torre | 3,13 | ~4,1 | densidad 800 con el tope de 70% |

La vivienda multifamiliar especial de R2 (casas) no cambia: sale de su propia regla. Las zonas de torre y C3 son donde la calculadora más suma. Son pocas hectáreas, pero ahí están los edificios.

## 3. Decisiones para Gonzalo

| # | Propuesta | Alternativa |
|---|---|---|
| 1 | **Premios del 4.3.8 lote por lote** con el optimizador de Tigre y San Fernando: a por el ancho (10% + 3%/m, hasta 25%), b, c y d optimizados con planta tipo de 190 m², d proporcional, e no se usa. Tope 70%, con la densidad en el mismo % | Seguir con el ×1,25 fijo de hoy |
| 2 | **Inciso b solo donde hay retiro lateral**: torres de T1 y T2, y C3 (6 m cuando se hacen, 7.3.3.9). Mismo criterio que San Fernando | b en todas las zonas: en R2, R3 y C1 lo tomaría casi siempre, porque la densidad corta antes que la envolvente, y todo multifamiliar llegaría a +70% |
| 3 | **Pisos del Código por zona** (tabla 1.2), no altura ÷ 2,80. La planta baja libre cuenta como piso | — |
| 4 | **Torres de T1, T1L y T2** como alternativa (1.3), con los laterales que crecen desde los 30 m y planta tipo de 190 m² | Solo entre medianeras |
| 5 | **Patio de manzana real** (1.4): manzana regular armada con las parcelas del padrón; si no se puede armar o es irregular, (L − 20) / 2; fondo mínimo 4 m; esquina sin fondo | (L − 20) / 2 siempre, como San Fernando. Más simple; en manzanas regulares grandes da menos fondo edificable |
| 6 | **Zonas por acera** (1.5): el lote frentista toma la franja en todo el lote para FOT, FOS y densidad (`corredor_frentista`, como en SF). La altura de la franja vale hasta 35 m de fondo y el resto lleva la de la zona vecina. Manzanas de más de 110 m: prorrateo y "casi" | Como San Fernando: altura de la franja en todo el lote y una señal si el lote pasa de 35 m |
| 7 | **Retiros de frente por zona y calle** (1.6), con C5 Ugarte sin premios y con plano límite | — |
| 8 | **Englobamiento normal.** El C.O.U. fomenta unificar en T1 y T2 y da premios sobre el lote unificado (4.3.8.5). Como en San Fernando | Siempre "casi", como en Tigre |
| 9 | **Bajar el padrón de ARBA del partido 110** (Vicente López) para el frente y la geometría de cada parcela, como con Tigre (057) y San Fernando (096) | — |

Parcela, calculadora y englobamiento quedan apagados en `municipio.yaml` hasta la primera corrida de Vicente López (última en la agenda), como en San Fernando. Ahí se comparan los resultados con y sin calculadora.

## 4. Implementación (01/12/2026)

- **Reglas:** `municipios/vicente_lopez/calculadora.yaml`.
- **`municipio.yaml`:** bloque `parcela` con `calculadora_tipo: pba`, el padrón `vicente_lopez` y `corredor_frentista` (C1A, C1B, C2, C3, C5, T3L, Rm1, Rm2). Todo queda en `false` hasta la primera corrida.
- **Zonas con calculadora:** `zonas_calculadora` = R2, R3, C1A, C1B, C2, C3, C5, T1, T1L, T2, T3L y R1/R2/R3 U14. Las demás (Rm, U, I1 U13, R4, C4) siguen con la fila de la planilla.
- **`src/calculadora_pba.py`, la misma de Tigre y San Fernando:**
  - `a_base` (10% desde los 10 m);
  - `b_tabla`;
  - torres con `pisos`, `lateral_crece` (0,10 m por metro sobre 30 m) y `b_solo_exceso`;
  - `frente_esquina`;
  - laterales de la zona desde el yaml (`lateral_uno_m`, `lateral_voluntario_min_m`);
  - patio de manzana: la manzana sale de unir las parcelas del padrón a 200 m; con el rectángulo cubierto en un 93% y lados al 80% es regular;
  - zona por acera: niveles de la franja hasta 35 m y los de la zona de atrás después;
  - `excepciones_calle` con `densidad`, `pb`, `sin_premios` y `flag`.
- **Tests:** 8 nuevos en `tests/test_calculadora_pba.py` (`test_vl_*`). Tigre y San Fernando no cambiaron; pasan los 148.
- **Agregado el 02/12/2026:**
  - **4.3.8.2 (aprobado por Gonzalo):** en una parcela con frente a una sola calle, si frente × fondo cubre menos del 85% de la superficie (`art_54.irregular`), los premios a, b y c valen en esa proporción. El d sigue sobre todo el lote. Lleva una señal para verificar.
  - **4.3.2 (corrección):** el FOS no sube con los premios (`fos_fijo`). La cuenta heredada de Tigre lo subía, porque el art. 54 de Tigre sí lo permite.
- **Simplificaciones:**
  - En el 4.3.8.2, el fondo es el mayor de la parcela medido desde la calle. El 85% es un margen del motor, no del Código. Las parcelas irregulares con salida a más de una calle (promedio por polígonos del mismo Título 4.3.8) siguen con el premio sobre todo el lote.
  - Los tramos de Laprida (C1) y de Ugarte (C5) no se distinguen: la excepción vale para toda la calle y lleva una señal para verificar.
  - En Libertador se toma 3 m de retiro, salvo T3L (4,50 m).
  - En Yrigoyen se toman 3 m (la acera SO entre Chacabuco y Maipú pide 6 m).
  - El plano límite de C5 Ugarte se toma como 4 pisos (promedio entre 5 adelante y 3 atrás).
