# Truck Trip Register (online)
SSG Softech Solution | 9993199719

1. **Supabase:** SQL Editor me `supabase_setup.sql` poora paste karke RUN karein.
2. **GitHub:** nayi *private* repo me yeh saari files upload karein.
3. **Streamlit Cloud:** Create app, repo chunein, main file `app.py`.
4. **Advanced settings > Secrets** me yeh bharein:

```toml
DATABASE_URL = "Supabase > Connect > Session pooler wali line yahan"
DB_PASSWORD = "Supabase database ka password"
APP_PASSWORD = "software kholne ka password"
```

- `DATABASE_URL` me `[YOUR-PASSWORD]` ko waisa hi rehne dein.
- Secrets sirf Streamlit me bharein, GitHub par kabhi na daalein.
- Offline version ka data lana ho: offline me backup lein, online me Settings / Backup se restore karein.
- Password bhool jayein to SQL Editor me `delete from truck_trip.settings where k = 'pw';` chalayein, phir APP_PASSWORD se login karein.
