#include <sqlite3.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum { STMT_SLOTS = 7 };

typedef struct {
    sqlite3 *db;
    sqlite3_stmt *statements[STMT_SLOTS];
} RoomSql;

RoomSql *room_sql_open(const char *path, int create, int *status) {
    RoomSql *handle = calloc(1, sizeof(*handle));
    if (handle == NULL) {
        *status = SQLITE_NOMEM;
        return NULL;
    }

    *status = sqlite3_open_v2(path, &handle->db,
                              SQLITE_OPEN_READWRITE | (create ? SQLITE_OPEN_CREATE : 0) | SQLITE_OPEN_FULLMUTEX,
                              NULL);
    if (*status == SQLITE_OK && sqlite3_db_readonly(handle->db, "main") != 0) {
        *status = SQLITE_READONLY;
    }
    if (*status == SQLITE_OK) {
        *status = sqlite3_busy_timeout(handle->db, 5000);
    }
    if (*status != SQLITE_OK) {
        sqlite3_close(handle->db);
        free(handle);
        return NULL;
    }
    return handle;
}

void room_sql_close(RoomSql *handle) {
    for (size_t i = 0; i < STMT_SLOTS; i++) {
        sqlite3_finalize(handle->statements[i]);
    }
    sqlite3_close(handle->db);
    free(handle);
}

int room_sql_exec(RoomSql *handle, const char *sql) {
    return sqlite3_exec(handle->db, sql, NULL, NULL, NULL);
}

sqlite3_stmt *room_sql_prepare(RoomSql *handle, uint32_t slot, const char *sql, int *status) {
    if (slot >= STMT_SLOTS) {
        *status = SQLITE_MISUSE;
        return NULL;
    }
    sqlite3_stmt **stmt = &handle->statements[slot];
    *status = SQLITE_OK;
    if (*stmt == NULL) {
        *status = sqlite3_prepare_v3(handle->db, sql, -1, SQLITE_PREPARE_PERSISTENT, stmt, NULL);
    }
    return *stmt;
}

void room_sql_reset(sqlite3_stmt *stmt) {
    sqlite3_reset(stmt);
    sqlite3_clear_bindings(stmt);
}

int room_sql_blob(sqlite3_stmt *stmt, int index, const uint8_t *bytes, size_t length) {
    if (length == 0) {
        return sqlite3_bind_zeroblob(stmt, index, 0);
    }
    return sqlite3_bind_blob64(stmt, index, bytes, length, SQLITE_TRANSIENT);
}

// Return 1 for equality, 0 for different bytes, or a negative SQLite code.
int room_sql_equal(sqlite3_stmt *stmt, int column, const uint8_t *bytes, size_t length) {
    const void *stored = sqlite3_column_blob(stmt, column);
    const int size = sqlite3_column_bytes(stmt, column);
    if (length != (size_t)size) {
        return 0;
    }
    if (length == 0) {
        return 1;
    }
    if (stored == NULL) {
        return -SQLITE_NOMEM;
    }
    return memcmp(stored, bytes, length) == 0;
}

int room_sql_copy(sqlite3_stmt *stmt, int column, uint8_t *out, size_t length) {
    if (length == 0) {
        return SQLITE_OK;
    }
    const void *stored = sqlite3_column_blob(stmt, column);
    if (stored == NULL) {
        return SQLITE_NOMEM;
    }
    if ((size_t)sqlite3_column_bytes(stmt, column) != length) {
        return SQLITE_MISMATCH;
    }
    memcpy(out, stored, length);
    return SQLITE_OK;
}
