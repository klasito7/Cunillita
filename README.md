# Cunillita

Puesto de diarios propio: tapas del día de diarios y revistas, tapas diarias de páginas web y un álbum de figuritas personalizadas.

**App:** https://klasito7.github.io/Cunillita/

## Cómo funciona
- `catalogo.json`: diarios y revistas de kiosko.net (sección, país y códigos posibles).
- `fuentes.json`: páginas web a las que el robot les saca una "tapa" todos los días (captura como en el celu).
- `.github/workflows/tapas.yml` + `scripts/tapas.py`: el robot corre 6:10, 9:10 y 13:10 (hora argentina), verifica las tapas de kiosko.net (`tapas/kiosko.json`) y guarda las capturas (`tapas/web/`, últimos 10 días). Se puede correr a mano desde **Actions → Tapas del día → Run workflow**.

## Agregar cosas
- **Revista de kiosko.net:** en la app, ⚙ → pegá el link de la página de la revista.
- **Página web:** agregá una línea en `fuentes.json` con `id`, `n` (nombre), `s` (sección: ar, dep, motor, mun, rev) y `url`.
- **Figuritas:** pestaña Figuritas → ＋ Nueva figurita. Se guardan en el navegador; usá **Respaldo** para bajarlas.
