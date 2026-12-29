"""The database a suite runs against: a pytest plugin, `postgres_testkit.fixtures`,
which pytest loads wherever this kit is installed. And what a suite holds a
repository to, by module: a write that leaves no column empty (`columns`), and one
that leaves committing to its caller (`transactions`)."""
