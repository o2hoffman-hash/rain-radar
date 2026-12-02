# מכ"ם גשם

דף אישי: מכ"ם גשם על תצ"א, גשם שנמדד בתחנות, ותחזית לכל נקודה שלוחצים עליה במפה.

- `index.html` – הדף (GitHub Pages).
- `collect.py` + `.github/workflows/collect.yml` – משימה אוטומטית שאוספת נתונים פתוחים מהשירות המטאורולוגי לענף `data`:
  - `latest_obs.json` – גשם בתחנות (כל ~10 דקות)
  - `obs_hourly/YYYY-MM.json` – ארכיון שעתי לבדיקת דיוק
  - `ims_fc.json` + `ims_fc_archive/` – תחזית השירות ליישובים (כל 3 שעות)

מקורות: השירות המטאורולוגי (השירות אינו אחראי למידע ואינו צד לפרסומו), RainViewer, Open-Meteo, Esri, OpenStreetMap.

Powered by Anomaly Corporation
