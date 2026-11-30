import duckdb
c = duckdb.connect('data/processed/v2026/bikeshare_v2026.duckdb', read_only=True)
for (t,) in c.execute('show tables').fetchall():
    print(t, c.execute(f'select count(*) from "{t}"').fetchone())
    for r in c.execute(f'describe "{t}"').fetchall():
        print('   ', r[0], r[1])
