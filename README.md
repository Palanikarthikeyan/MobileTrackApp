# MobileTrack prototype

A Streamlit web prototype for a five-person field team. It includes an employee location-sharing view, a manager team map, online/offline indicators, SQLite history, and estimated time spent at each stop. The seeded employee names are examples; edit the `EMPLOYEES` list near the top of `app.py` to use your team names.

## Run locally

Python 3.14.2 and SQLite are compatible with this app. From this directory:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open the local URL Streamlit prints. Choose **Employee sharing**, select the employee profile, and press **Start sharing** in the location card. Allow the browser to use device location. In another browser tab, choose **Manager dashboard** to see saved reports.

## Location and offline behavior

- Location is collected only after the employee presses **Start sharing** and grants browser permission. The employee can stop at any time.
- Browser geolocation requires HTTPS, except for localhost. A deployed app must use HTTPS.
- The browser component stores reports in local browser storage while offline and sends them when the connection returns. The app server can only mark an employee online when it receives a recent check-in (within 75 seconds).
- A location stay is an estimate: consecutive reports within 140 meters and 10 minutes are treated as one stop. Sparse reports cannot prove that a person stayed at an exact address.
- Keep the employee page open for consistent reporting. Mobile operating systems may suspend background browser pages.

## Prototype limits

This is a local evaluation prototype, not a production monitoring system. It has no login or role-based access control: anyone who can open the app can choose a manager or employee view. Do not expose it to the public internet or use it for personnel decisions until authentication, access controls, HTTPS, retention rules, and an employee consent/policy workflow are added. The SQLite database is created at `data/mobiletrack.sqlite3` the first time the app starts. For the later native mobile app, keep this event model but put an authenticated HTTPS API between mobile clients and SQLite instead of having phones connect directly to the database.

