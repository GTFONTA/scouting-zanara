# CABA — registro de errores de la corrida

Errores que encuentra Gonzalo revisando los resultados (corrida del 20/11/2026 03:00, reproceso con los ajustes del
20/11). Se registran de a uno y se corrigen todos juntos al final, cuando Gonzalo avise que terminó.

| # | Publicación | SMP | Qué dice el motor | Qué es en realidad | Causa | Posible corrección |
|---|---|---|---|---|---|---|
| 1 | [Venta Lote en Congreso](https://www.zonaprop.com.ar/propiedades/clasificado/vecltrin-venta-lote-en-congreso-58275480.html) (zonaprop-58275480), Av. Entre Ríos e Independencia | 025-007-002C | Oportunidad: 2.500 m² de terreno, emparejado con 3 parcelas (002C + 002H + 001E = 2.508 m²), 21.624 m² construibles, incidencia 73 USD/m² (ratio 0,12) | Lote de **7,68 × 34,77 = 267 m²**, que coincide con la parcela del pin (259 m²). Los 2.500 m² del aviso son los **m² construibles**, no el terreno | (a) El aviso carga en "superficie total" los m² construibles; las medidas reales están en la descripción. (b) El emparejamiento sumó dos vecinas y encontró por casualidad 2.508 m², una combinación que no es el lote | (a) Si la descripción dice "LOTE A × B" (o el frente y el fondo) y A × B coincide con la parcela del pin, usar A × B como superficie. (b) Exigir que las vecinas emparejadas sean del mismo tamaño razonable, o que la combinación sea coherente con el frente del texto (7,68 m), y desconfiar cuando una vecina sola es mucho más grande que el lote |
| 2 | [Lote en Venta – Oportunidad de Desarrollo en Barracas](https://www.zonaprop.com.ar/propiedades/clasificado/vecltrin-lote-en-venta-oportunidad-de-desarrollo-en-barracas-57927892.html) (zonaprop-57927892), Uspallata 900 | 008-004-001G | Oportunidad: 1.530 m² de terreno, emparejado con 3 parcelas (001G + 001J + 001F = 1.585 m²), 6.976 m² construibles, incidencia 54,5 USD/m² (ratio 0,18) | Lote de **9 × 16 = 144 m²** según "Características generales" (frente 9, largo 16). La descripción dice que admite hasta 1.753 m² construibles. Los 1.530 m² "tot." no son el terreno | Igual que el #1: (a) la superficie del aviso no es la del terreno, y el frente y el largo estructurados de Zonaprop la contradicen; (b) el emparejamiento encontró una combinación casual de 3 parcelas que suman parecido (la del pin tiene 586 m² y 37,7 m de frente, otro lote) | (a) Si el aviso trae frente y largo (campos de Zonaprop o texto) y frente × largo es mucho menor que la superficie, usar frente × largo como terreno (o marcar "superficie dudosa"). (b) La misma del #1: el frente del aviso (9 m) no es compatible con 3 parcelas que suman 37,7 m o más de frente |
| 3 | [Córdoba 4100 Lote en Esquina Petit Hotel Capacidad Constructiva 1200 m No Aph](https://www.zonaprop.com.ar/propiedades/clasificado/vecltrin-cordoba-4100-lote-en-esquina-petit-hotel-capacidad-44057364.html) (zonaprop-44057364), Córdoba 4100 esq. Palestina | 031-096-009A | Oportunidad: 1.200 m² de terreno (tipología terreno), emparejado con 3 parcelas (009A + 008 + 007 = 1.249 m²), 10.120 m² construibles, incidencia 97,8 USD/m² (ratio 0,18), sin FOT en Ciudad 3D | **Lote de 110 m²** en esquina con un petit hotel de 365 m² cubiertos (PB, 1° y 2° de 110 m² + subsuelo de 35 m²). Los 1.200 m² son la **capacidad constructiva** que estima el aviso, cargada como superficie total **y** como "Superficie del terreno" en las características | (a) El aviso pone la capacidad constructiva en vez del terreno, incluso en el campo estructurado; el valor real ("LOTE 110 mts") solo está en la descripción. (b) Emparejamiento casual otra vez (la parcela del pin tiene 900 m² y 27,67 m de frente; el lote real es de 110 m²). (c) Es un petit hotel, no un terreno | (a) Leer en la descripción "LOTE <n> m" o "terreno de <n> m²" y "capacidad constructiva <n>": si la superficie del aviso es igual a la capacidad constructiva, usar el lote como terreno. (b) La misma del #1 y #2. (c) Si el texto dice "petit hotel" o "casa", tomarlo como casa (sin cambio en el cálculo, pero sí en el reporte) |
| 4 | [Terreno en venta en Belgrano](https://www.zonaprop.com.ar/propiedades/clasificado/vecltrin-terreno-en-venta-en-belgrano-54572832.html) (zonaprop-54572832), Argerich 3200 | 071-038-007B (pin) | Oportunidad: 2.620 m² de terreno, emparejado con "007B + 007A + 007A" (2.544 m²), 6.814 m² construibles, incidencia 64,6 USD/m² (ratio 0,23), sin FOT en Ciudad 3D | Según la foto satelital del aviso y el mapa de la Ciudad, el lote es **Argerich 3215, de 100 m²** (8,50 × 11,76; casa de 235 m² cubiertos). Los 2.620 m² no aparecen explicados en ningún lado del aviso | (a) Superficie del aviso falsa, sin nada en la descripción que la corrija. (b) El pin del portal cae en otra parcela (Argerich 3243, 638 m²). (c) **Bug del emparejamiento:** sumó la misma vecina dos veces (007A). Ciudad 3D y el catastro escriben el SMP con distinta mayúscula ("007a" / "007A"), la lista no detecta el duplicado y una parcela grande cuenta doble | (a) Ver si el campo frente/fondo o la foto ayudan; si no, solo se detecta como implausible: lote "de 2.620 m²" a 168 USD/m² en Belgrano, o superficie muy distinta de todas las parcelas cercanas → superficie dudosa, como mucho casi. (b) Ninguna directa: es el pin del portal. (c) Normalizar el SMP (mayúsculas) antes de armar las vecinas y no repetir parcelas en una combinación |
| 5 | [Venta Lote Villla Urquiza en Oportunidad](https://www.zonaprop.com.ar/propiedades/clasificado/vecltrin-venta-lote-villla-urquiza-en-oportunidad-59528524.html) (zonaprop-59528524), Valdenegro al 2600 (entre Nahuel Huapi y Pedro Ignacio de la Rivera) | 053-029-015A (pin) | Oportunidad: 1.395 m² de terreno, emparejado con 3 parcelas (015A + 014 + 018 = 1.400 m²), 5.231 m² construibles (USAB 2, PB+4), incidencia 143,2 USD/m² (ratio 0,25) | **Parcela de 212 m²**, de 12,30 × 17,25, según la descripción ("Superficie de parcela: 212m²"). La propia descripción estima 1.116 m² vendibles. Los 1.395 m² son la superficie construible | (a) El aviso pone lo construible como superficie total; la descripción trae la superficie de la parcela, el frente y el fondo. (b) Los campos estructurados también están mal: "Largo del terreno: 1730" (son 17,30 m con la coma perdida). (c) Emparejamiento casual (la parcela del pin tiene 305 m² y 7,7 m de frente; no es el lote) | (a) Leer "superficie de (la) parcela / terreno / lote: <n> m²" en la descripción y preferirla a la superficie total si es mucho menor. (b) Un frente o un largo de más de 100 m en un lote de CABA es un error de coma: dividir por 100 o descartar el dato. (c) La misma del #1 y #2: frente del aviso (12,30 m) contra frente sumado de las parcelas emparejadas |
| 6 | [Terreno Thames Al 2400](https://www.zonaprop.com.ar/propiedades/clasificado/vecltrin-terreno-thames-al-2400-59245383.html) (zonaprop-59245383), Thames al 2471, a 30 m de Av. Santa Fe | 019-172-005J (pin, Thames 2451) | Oportunidad: 1.700 m² de terreno, emparejado con 3 parcelas (005J + 004A + 005K = 1.518 m², dentro del ±15%), 14.763 m² construibles (C.M., PB+9 + 2 retiros + basamento), incidencia 145,8 USD/m² (ratio 0,25) | Lote de **7,75 × 17,41 = 135 m²** (descripción). Los campos estructurados dicen 7 × 17 = 119 m², coherentes. La descripción dice "1.700 metros cuadrados construibles": es el mismo número que la superficie total | (a) Superficie total = m² construibles, y la descripción lo dice con esas palabras. (b) Frente y largo estructurados (7 × 17) bien cargados, pero el motor no los compara con la superficie. (c) Emparejamiento casual: la parcela del pin (451 m², 17,4 m de frente) es otro lote, y la suma entró en el ±15% | (a) Si la descripción dice "<n> m² construibles" (o "capacidad constructiva <n>") y n coincide con la superficie del aviso, no usar esa superficie como terreno. (b) Frente × largo de los campos estructurados contra la superficie: si da menos de la mitad, usar frente × largo (después de filtrar errores de coma, #5). (c) La misma del #1 y #2 |
| 7 | [Venta de Terreno en Caballito](https://www.zonaprop.com.ar/propiedades/clasificado/vecltrin-venta-de-terreno-en-caballito-59645234.html) (zonaprop-59645234), Formosa 50/52/54, a metros de Av. La Plata | 040-143-027C (Av. La Plata 541) | Oportunidad: 2.056 m² de terreno, **parcela "coincidente"** (catastro 1.901 m², dentro del ±15%), C.M. 31,2 m, 14.763 m² construibles, incidencia 96,5 USD/m² (ratio 0,27) | Lote de **8,67 × 39,97 = 347 m²** (descripción y características). La descripción dice "Sup vendible 2056 mts" y "Altura 22.80 mts" (U.S.A.A., no C.M.) | (a) Superficie total = superficie vendible ("Sup vendible 2056"). (b) Pin genérico del portal: se ubicó por la dirección (Formosa 50) y cayó en la parcela de la esquina sobre Av. La Plata (Av. La Plata 541, 1.901 m², 31,3 m de frente), que **por casualidad** coincide con la superficie inflada. Así el motor la dio por buena y además usó la altura de la avenida (31,2 m en vez de 22,8 m) | (a) Sumar "vendible" a las frases a detectar ("m² construibles", "capacidad constructiva", "sup. vendible"): si el número coincide con la superficie del aviso, no es el terreno. (b) La coincidencia de superficie no alcanza cuando la ubicación es dudosa (pin genérico o geocodificada): pedir también que la dirección del catastro sea la del aviso (Formosa, no La Plata), o que el frente del aviso coincida |

## Correcciones del 23/11/2026 (errores #1 a #7)

Gonzalo pidió corregir después del #7. Va en la parte común (`src/normalize.py`), así que rige en los cuatro municipios.

**Superficie del lote** (`lot_from_text`). Si la superficie del aviso no es la del lote, se reemplaza por la que se lee, en este orden:
1. **Superficie escrita en el texto:** "Superficie de parcela: 212 m²", "LOTE 110 mts", "Terreno 248 m²".
2. **Frente × largo de los campos del portal,** si dan menos de la mitad de la superficie. Antes se corrige la coma perdida: un largo de 1.000 m o más se divide por 100.
3. **Medidas "A × B" del texto,** cuando su frente coincide con el frente del aviso, o cuando el texto dice que la superficie es construible.
4. **Si el aviso dice que esos m² son "construibles", "vendibles" o "capacidad constructiva"** (el número pegado a la palabra) y no da el lote, se descarta como `superficie_construible`.

El texto de la página de resultados de Zonaprop no es el de la ficha: escribe "7. 68 X 34. 77", "1. 116 m²", "12, 30 m" y hasta "25oo M2". Esos formatos también se leen.

No se corrige en tres casos:
- el texto dice que se venden varios lotes juntos ("2 lotes", "lotes linderos", "lotes N° 11 y 12", "unificados"). Una frase como "tenemos más lotes" no cuenta;
- alguna superficie del texto coincide con la del aviso;
- el "terreno" nombrado es un patio, jardín o espacio descubierto.

El aviso lleva la alerta `superficie_corregida (el aviso dice X m²; …)`.

**Emparejamiento de CABA:**
- el SMP se compara en mayúsculas (#4): una parcela nunca cuenta dos veces;
- con el frente del aviso conocido, la suma de frentes de las parcelas emparejadas tiene que andar entre 0,6 y 1,6 veces ese frente (#1, #2, #5);
- con ubicación dudosa (pin genérico del portal o dirección geocodificada), una parcela que coincide en superficie pero está sobre otra calle no se toma por buena (`parcela_en_otra_calle`, #7);
- **suma de parcelas solo si el aviso dice que son varios lotes** (#2, #6). Con hasta 6 vecinas, casi siempre hay alguna suma de 2 o 3 parcelas a ±5% de una superficie inflada. Sin esa mención queda como casi, con la alerta `suma_de_parcelas_sin_mencion`. Una vecina sola (el pin corrido a la parcela de al lado) sigue valiendo;
- **pin lejos de su barrio** (#1): un pin a más de 2,5 km de la mediana de los avisos de su barrio, cuya parcela no está sobre la calle del aviso, queda como casi (`pin_lejos_del_barrio`).

En la corrida real, sobre el texto que baja Zonaprop:

| # | Estado |
|---|---|
| 1 | Superficie corregida: 7,68 × 34,77 = 267 m². Pero el pin de Zonaprop cae en Av. Cabildo 2495 (Belgrano), con una parcela de 259 m² que coincide por casualidad. Pasa a casi por `pin_lejos_del_barrio` |
| 2 | La ficha da 9 × 16, pero la página de resultados no trae esos campos. Pasa a casi: la suma de 3 parcelas sin mención de varios lotes |
| 3 | Corregido: LOTE 110 m² → descartado por superficie chica. La tipología "petit hotel" sigue como terreno |
| 4 | Sin corregir la superficie (el aviso no da ninguna pista). Queda como casi: ninguna parcela empareja |
| 5 | Corregido: Superficie de parcela 212 m² → descartado (m² insuficientes) |
| 6 | El texto de Zonaprop viene cortado ("7. 75 x [Ver datos] metros cuadrados construibles"). Pasa a casi: la suma de 3 parcelas sin mención de varios lotes |
| 7 | Corregido: 8,67 × 39,97 = 347 m² → descartado por ubicación dudosa (pin genérico y parcela en otra calle) |

**En San Isidro** (corrida del 23/11 10:30), la misma corrección acertó en:
- galpón de Villa Adelina: 320 m² de lote con 793 cubiertos;
- galpón de Martínez: 710 m² con 2.000 cubiertos;
- edificio en Beccar: 248 m²;
- lote de Diego Palma: 411 m²;
- casa de Martínez: 198 m².

Se agregó la excepción del patio por el galpón de Beccar ("terreno de 250 m² descubierto").

## Errores #8–#10 (Gonzalo, 24/11/2026): la superficie del aviso es la cubierta

| # | Aviso | Dice | Lote real (mapa.buenosaires.gob.ar) | Por qué pasó |
|---|---|---|---|---|
| 8 | [Terreno a La Venta Recoleta](https://www.zonaprop.com.ar/propiedades/clasificado/vecltrin-terreno-a-la-venta-recoleta-55015057.html), M. T. de Alvear 1400 | 1400 m² tot. / 1400 cub. | 7,50 × 30 (Alvear 1459: 228 m², 7,55 × 30,20) | Texto "Lote 7. 50 x 30 metros" sin palabra de construible; se emparejó con la vecina 007-033-007A (1323 m²) porque se parecía a los 1400 |
| 9 | [Palermo: Galpón 562 m²](https://www.zonaprop.com.ar/propiedades/clasificado/veclbgin-palermo:-galpon-562-m-sup2--con-entrada-para-camiones-60250503.html), Cabrera 3959 | 562 m² (tot. = cub.) | 525 m² (Cabrera 3957, 019-008-020: 525 de lote, 562 cubiertos) | "562 M2 cubiertos sobre lote de 525 M2": 525 estaba a menos del 10% de 562 y se tomó como la misma superficie; se emparejó con 019-008-019 (594 m²) |
| 10 | [Casa en Palermo Soho](https://www.zonaprop.com.ar/propiedades/clasificado/veclcain-casa-en-palermo-soho-con-patio-cochera-terraza-60077951.html), Cabrera 5246 | 365 m² tot. / 345 cub. | 200 m² (031-116-040: 200 de lote, 354 cubiertos) | El texto no da el lote ("354 m² cubiertos sobre lote propio"). El pin caía en la parcela correcta, pero se emparejó con una vecina de Godoy Cruz (330 m²) |

**Causa común:** el portal carga la superficie cubierta (o la construible) como total, y el emparejamiento buscaba una parcela vecina que se pareciera a ese número inflado.

**Corrección:**
- **Texto** (`lot_from_text`, común a los cuatro municipios): si la superficie del aviso es la cubierta (la cubierta del portal es igual a la total, o el texto dice "X m² cubiertos" con X igual a la superficie), un lote más chico que se lea en el texto se toma como el lote: "lote de 525 M2", "Lote 7. 50 x 30", "sobre lote 10x40". Las medidas tienen que estar junto a "lote", "terreno" o "parcela" (no "Play Room (6x9)"). Si las medidas del texto dan la superficie ("lote de 17,32 x 68,60, total 1188 m²"), la superficie es el lote.
- **Catastro de CABA** (`listed_covered`): si la superficie del aviso (total o cubierta) es la **superficie cubierta del catastro** ±5% de una parcela sobre la calle del aviso con lote más chico, se usa el lote del catastro. Vale para la parcela del pin y, antes que el emparejamiento por superficie, para las vecinas. Alerta `superficie_es_la_cubierta`; `tolerancia_cubierta` en `municipio.yaml`.

**En San Isidro** (golden del 09/11 y 02/11), la corrección del texto saca una oportunidad: el edificio de Av. Rolón ("1400 m² cubiertos sobre lote 10x40", 400 m² de lote). También corrige seis descartados: tres galpones, dos edificios y un chalet, todos con "X cubiertos sobre lote de Y".

Ajustes que salieron de la revisión:
- **Otra publicación del mismo inmueble** (`share_surface`, común a todos): si una publicación corrigió su superficie desde el texto y otra del mismo inmueble (mismo precio, mismo lugar, y su superficie igual a la original de la corregida) no tiene texto para corregirse, toma el lote corregido. Ejemplo en San Isidro: el "Galpón - Beccar" de Mercado Libre, sin descripción, decía 1783 m² y toma los 1084 m² de Zonaprop.
- **Varios lotes con el texto pegado**: "san isidrolote N° 11 y 12" y "opción de comprar por separado" cuentan como varios lotes (Lomas Jockey, 1705 m²).
- La regla del catastro no mira las calles transversales ("Cabrera 3959. Entre Gascón y…" no está sobre Gascón) y no se aplica si la superficie ya se corrigió al lote desde el texto.

## Error #11 (Gonzalo, 01/12/2026): parcelas en propiedad horizontal sumadas al lote

Desde este error, cada uno lleva su estado en los otros municipios (ver "Pendientes para otros municipios" al final).

| # | Aviso | Qué dice el motor | Qué es en realidad | Causa |
|---|---|---|---|---|
| 11 | [Venta Terreno en calle Sarmiento entre Rodríguez Peña y Montevideo. Anteproyecto](https://terreno.mercadolibre.com.ar/MLA-3924405992-venta-terreno-en-calle-sarmiento-entre-rodriguez-pena-y-montevideo-anteproyecto-_JM) (mercadolibre-MLA3924405992), cargado como "Montevideo al 1600" | Casi multifamiliar: 2.000 m² emparejados con 007-022-001A + 007-022-031 (2.270 m²), 8.381 m² construibles, incidencia 77,6 | Las dos parcelas son edificios en **propiedad horizontal**: Guido 1612 (PB+21, 77 UF; es la del pin) y Montevideo 1562 (PB+13, 444 UF). No se le compran a un solo dueño, y un terreno no puede ser ninguna de las dos | El emparejamiento de CABA sumaba vecinas sin mirar si estaban en PH, aunque el catastro de la Ciudad lo trae (`propiedad_horizontal`, `pisos_sobre_rasante`, `unidades_funcionales`). La regla del 28/11 (lindero solo si es de un solo dueño: lote, casa, galpón, local o edificio indiviso) estaba solo en el englobamiento de San Isidro |

Además: el mismo aviso está en Zonaprop (zonaprop-57114489) con **255 m²** y el mismo precio, y el pin de los dos portales cae en Guido y Montevideo, no sobre Sarmiento (el título dice Sarmiento entre Rodríguez Peña y Montevideo, a ~1 km). Los 2.000 m² de Mercado Libre no son el lote. Queda anotado para un próximo arreglo: dos publicaciones del mismo inmueble con superficies muy distintas, y la dirección del título que contradice la del aviso.

**Corrección (motor de CABA, `src/motor_caba.py`, función `in_ph`):** una parcela que el catastro de la Ciudad marca en PH (`propiedad_horizontal = Si`, AGIP 2008):
- nunca entra en una suma de parcelas ni se toma como "la vecina" donde cayó mal el pin (alerta `vecinas_en_PH`). Si la del pin es PH, tampoco se suma con nada;
- si es la parcela del aviso (coincide en superficie), se queda como su parcela pero va como mucho a casi (alerta `parcela_en_PH`, vía "parcela en propiedad horizontal, PB+n, N UF"). No se descarta, porque el dato es de 2008, y en PH chicos el aviso puede ser una sola unidad (incidencia falsa) o el lote entero;
- la regla de la superficie cubierta del catastro (#10) sigue valiendo en parcelas en PH: "Mario Bravo 300" (356 m² cubiertos sobre 154 de lote, PB+1 con 6 UF) mantiene el lote de 154.

**Reproceso de la corrida del 27/11 04:00** (`runs/caba/2026-11-27_0400_ph/`):

| | Antes | Ahora |
|---|---|---|
| Oportunidades | 120 | 78 |
| Casi | 712 | 810 |
| Gran predio | 238 | 241 |

- 37 oportunidades pasan a casi: 18 porque su parcela era una vecina o una suma con PH y ya no empareja; 16 porque su propia parcela está en PH (8 PH chicos de PB+1 a PB+3, y 8 edificios de PB+9 a PB+27); 3 por otros motivos.
- 52 descartados pasan a casi y 4 a gran predio. Antes se descartaban porque se calculaban sobre una vecina o una suma con PH. Ahora quedan sin emparejar, y sin parcela el motor calcula sin frente (eficiencia 0,85, sin basamento) y da más m². Es el comportamiento que ya tenían los avisos sin emparejar; queda para revisar si ese cálculo es demasiado generoso.
- El aviso del #11 queda como casi, "parcela sin emparejar", con las dos alertas de PH.

## Error #12 (Gonzalo, 01/12/2026): avisos finalizados que siguen en el mapa

- **Qué vio Gonzalo:** varios hits del mapa ya no están publicados. Por ejemplo, el [galpón de Cabrera 3959](https://www.zonaprop.com.ar/propiedades/clasificado/veclbgin-palermo:-galpon-562-m-sup2--con-entrada-para-camiones-60250503.html) (zonaprop-60250503): "Este aviso ya no está publicado. Fue finalizado por el anunciante".
- **Causa:** no hay un rechequeo de avisos. En CABA, Zonaprop se baja de forma incremental (`fetch_zonaprop_incremental`), y un aviso solo se da de baja cuando su búsqueda termina un barrido completo y el aviso no apareció. Con 45 páginas por corrida, un barrido completo de las 4 búsquedas son ~250 páginas, unas 6 corridas; en la rotación semanal, ~6 semanas. Además, CABA no corre desde el 27/11, porque la primera descarga de Tigre y San Fernando tiene prioridad en la agenda. El galpón se vio por última vez el 20/11, y la búsqueda de galpones no se volvió a recorrer desde entonces. Mercado Libre se baja completo en cada corrida, así que ahí las bajas desaparecen solas. El mapa es una foto de la última corrida (27/11).
- **Edad de los hits del mapa** (corrida del 27/11, con el arreglo del #11), según la última vez que se vio cada aviso de Zonaprop en el stock: oportunidades, 62 de Zonaprop (5 vistos por última vez el 19–20/11, el resto entre el 24 y el 27/11); grandes predios, 154 (48 del 19–20/11); casi, 523 (125 del 19–20/11).
- **Arreglo (Gonzalo eligió solo el rechequeo, sin cambios en el mapa):** cada corrida de CABA, después de las novedades, abre la ficha de hasta 15 hits de Zonaprop de la última corrida real: oportunidades primero, después grandes predios, y dentro de cada grupo el que hace más que no se ve. Saltea los vistos o chequeados en los últimos 6 días. Las fichas salen de las 45 páginas de la corrida. Un aviso finalizado sale del stock y, por lo tanto, de la corrida, del mail y del mapa. Solo se da de baja si la página lo dice claramente ("ya no está publicado", "fue finalizado por") o con un 404/410; lo dudoso queda. `incremental.rechequeo` en `municipio.yaml`; `hits_to_recheck` y `recheck` en `src/fetch.py`; tests en `tests/test_incremental.py`.
- **Simulación con los datos del 27/11** (sin consultar el portal): 381 hits candidatos. El galpón de Cabrera 3959 entra en el puesto 13 de la primera tanda. Con 15 por corrida, las oportunidades de Zonaprop (~60) quedan rechequeadas en unas 4 corridas; los grandes predios tardan más.
- **A confirmar en la primera corrida real:** el formato de la ficha finalizada salió de la captura (texto en la misma URL). Si Zonaprop respondiera distinto, las fichas quedan "sin interpretar" y no se da de baja nada; si no se interpreta ninguna, es falla en el mail.
- **Es general o propio de CABA:** el mecanismo incremental es común (`src/fetch.py`). Lo usan CABA y Tigre (`data/incremental_zonaprop_tigre.json.gz`). San Isidro baja todo cada semana, así que ahí un aviso finalizado dura como mucho una semana.

## Error #13 (24/12/2026): avisos perdidos porque USIG contesta un texto en vez de las coordenadas

- **Qué se veía:** falla de "Ciudad 3D" en el mail y en la agenda, `AttributeError: 'str' object has no attribute 'get'`, y 1 o 2 avisos por corrida descartados como `error_evaluacion`: `MLA4276280122` (08/12 y 09/12), `MLA4313762806` y `MLA4307053402` (15/12).
- **Causa:** no era Ciudad 3D sino el geocodificador de USIG, que se usa en los avisos sin pin. Para algunas alturas redondas reconoce la dirección (`TipoResultado: DireccionNormalizada`), pero en `GeoCodificacion` contesta el texto `"ErrorCalleInexistente"` en vez de `{x, y}`. Pasa con Plaza 4400, 4300 y 4200 y con Ricardo Gutiérrez 3100 y 3200; con Plaza 4450 o Ricardo Gutiérrez 3150 contesta bien. `geocode` (`src/motor_caba.py`) esperaba siempre un objeto.
- **Corrección:** si contesta un texto y la altura es una centena justa ("Plaza al 4400" es la cuadra del 4400 al 4499), se consulta una vez más a mitad de cuadra (4450). Si tampoco lo ubica, o si la altura es exacta, el aviso queda como `sin_ubicacion`, sin falla. Test: `test_caba_geocoder_error_string_on_a_round_number`.
- **Caché:** no había entradas malas. El error saltaba antes de guardar la respuesta, así que no hubo que sacar nada.
- **Los tres avisos, con el arreglo:**

| Aviso | Resultado |
|---|---|
| `MLA4276280122` y `MLA4307053402` (el mismo lote de 318 m², Plaza al 4400, Saavedra, USD 270.000) | Casi multifamiliar: 1.187 m² construibles, 258,7 USD/m² con plusvalía, ratio 0,83. La parcela es dudosa: el punto cae en Correa 4050 y el motor suma dos parcelas (298 m²) que el aviso no menciona. Hay que verificar el lote a mano |
| `MLA4313762806` (285 m², Ricardo Gutiérrez al 3100, Villa del Parque, USD 330.000) | Descartado por `incidencia_alta` (ratio 1,54). Calculado sin emparejar la parcela: el punto cae en Melincué 3111, de 117 m² |

- **Es general o propio de CABA:** propio de CABA. Los otros municipios no usan USIG.

## Pendientes para otros municipios

| Error | San Isidro | Tigre | San Fernando | Vicente López |
|---|---|---|---|---|
| #11 PH sumados al lote | **Revisar.** El englobamiento ya excluye PH (subparcelas de ARBA, OpenStreetMap y avisos de PH; `data/ph_san_isidro.json`). Pero el emparejamiento de la Fase 4 (`src/catastro.py`, hasta 3 linderas a ≤ 10 m del pin con ±3%) y el del padrón (`src/padron.py`) suman linderas sin mirar si son PH. Tampoco se marca cuando la parcela del aviso es PH | **Revisar.** Mismo código que San Isidro, y sin `data/ph_tigre.json` | **Revisar.** Igual que Tigre | **Revisar.** Igual que Tigre (padrón recién bajado) |
| #11 bis: dos publicaciones del mismo inmueble con superficies muy distintas (2.000 y 255 m²), y la dirección del título que contradice la del aviso | Revisar | Revisar | Revisar | Revisar |
| #12 avisos finalizados que siguen en el mapa (arreglado en CABA con `incremental.rechequeo`) | No aplica en la práctica: descarga completa semanal (como mucho una semana de atraso) | **Aplica**: Zonaprop incremental, igual que CABA; alcanza con copiar el bloque `rechequeo` a su `municipio.yaml` | **Aplica**: también incremental; igual que Tigre | Revisar: todavía no tiene corridas (la carpeta del municipio está en otra rama) |
