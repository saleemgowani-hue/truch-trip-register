# Truck Trip Register (online)
SSG Softech Solution | 9993199719

1. **Supabase:** SQL Editor me pehle `supabase_setup.sql`, phir `supabase_update.sql` poora paste karke RUN karein (dono ek-ek baar).
2. **GitHub:** nayi *private* repo me yeh saari files upload karein.
3. **Streamlit Cloud:** Create app, repo chunein, main file `app.py`.
4. **Advanced settings > Secrets** me yeh bharein:

```toml
SUPABASE_URL = "https://PROJECT.supabase.co"
SUPABASE_KEY = "Supabase ki secret key"
APP_PASSWORD = "software kholne ka password"
```

- Secrets sirf Streamlit me bharein, GitHub par kabhi na daalein.
- Offline version ka data lana ho: offline me backup lein, online me Settings / Backup se restore karein.
- Password bhool jayein to SQL Editor me `delete from truck_trip.settings where k = 'pw';` chalayein, phir APP_PASSWORD se login karein.
