import duckdb

con = duckdb.connect("artifacts/stormsage.duckdb")
print(con.execute("PRAGMA table_info('train_matrix')").fetchall())

