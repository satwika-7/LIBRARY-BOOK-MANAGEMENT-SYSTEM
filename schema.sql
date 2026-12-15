-- Run this in MySQL Workbench or the MySQL command line.
CREATE DATABASE IF NOT EXISTS library_db
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

-- Optional dedicated database account (change the password before running):
-- CREATE USER 'library_user'@'localhost' IDENTIFIED BY 'your_password';
-- GRANT ALL PRIVILEGES ON library_db.* TO 'library_user'@'localhost';
-- FLUSH PRIVILEGES;

USE library_db;
-- Flask-SQLAlchemy creates the tables when you run: flask --app app init-db
