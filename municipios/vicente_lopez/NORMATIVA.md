# Vicente López — normativa y decisiones a validar

**Fuente:** UrbaSIG de la Provincia (`urbasig:_zonificacion`, partido 110), con la capa del 12-2020. La base es el Código de Ordenamiento Urbano (Ord. 14.509/00 y modificatorias). Lo baja `python tools/municipio_pba.py vicente_lopez`.

La lectura del C.O.U., las diferencias con UrbaSIG y las 8 decisiones para Gonzalo están en `GUIA_NORMATIVA.md` (26/11/2026). Mientras Gonzalo no decida, el motor usa las reglas generales de los partidos de la Provincia: FOT y densidad de UrbaSIG (el máximo entre el actual y el potencial) y multifamiliar según la densidad. Las excepciones a esas reglas son R1 e I1 sin multifamiliar, R2 con multifamiliar y C4 condicional. Se suma el tope por densidad de 30 m²/hab.
