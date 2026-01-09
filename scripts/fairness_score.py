# scripts/fairness_score.py
import os, sqlite3
DB=os.getenv("BOT_DB","data/bot.db")

def main():
    conn=sqlite3.connect(DB); conn.row_factory=sqlite3.Row
    cur=conn.cursor()
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS reader_stats(
      reader_id INTEGER PRIMARY KEY,
      yes_count INTEGER DEFAULT 0,
      decline_count INTEGER DEFAULT 0,
      completed_count INTEGER DEFAULT 0,
      score REAL DEFAULT 0
    );
    """)
    # ensure all readers present
    cur.execute("INSERT OR IGNORE INTO reader_stats(reader_id) SELECT id FROM readers")

    # reset
    cur.execute("UPDATE reader_stats SET yes_count=0, decline_count=0, completed_count=0, score=0")

    # yes = confirmed
    cur.execute("""
      UPDATE reader_stats SET yes_count=COALESCE((
        SELECT COUNT(*) FROM assignments a
        WHERE a.reader_id=reader_stats.reader_id AND a.status='confirmed'
      ),0)
    """)

    # decline = declined/late/no_show
    cur.execute("""
      UPDATE reader_stats SET decline_count=COALESCE((
        SELECT COUNT(*) FROM assignments a
        WHERE a.reader_id=reader_stats.reader_id AND a.status IN ('declined','late','no_show')
      ),0)
    """)

    # completed (actually read)
    cur.execute("""
      UPDATE reader_stats SET completed_count=COALESCE((
        SELECT COUNT(*) FROM assignments a
        WHERE a.reader_id=reader_stats.reader_id AND a.read=1
      ),0)
    """)

    # score: lower = higher priority next time
    cur.execute("""
      UPDATE reader_stats
      SET score = 3.0*completed_count + 1.0*yes_count - 2.0*decline_count
    """)

    conn.commit()

    # show table
    cur.execute("""
      SELECT r.name, r.phone, s.yes_count, s.completed_count, s.decline_count, s.score
      FROM reader_stats s JOIN readers r ON r.id=s.reader_id
      ORDER BY score ASC, completed_count ASC, yes_count ASC, r.name
    """)
    print("Name, Phone, Yes, Completed, Declined, Score")
    for row in cur.fetchall():
        print(f"{row['name']}, {row['phone']}, {row['yes_count']}, {row['completed_count']}, {row['decline_count']}, {row['score']:.1f}")
    conn.close()
    print("✅ fairness scores updated")

if __name__=="__main__":
    main()

