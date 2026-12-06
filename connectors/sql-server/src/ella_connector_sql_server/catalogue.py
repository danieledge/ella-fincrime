"""Fixed read-only catalogue queries: privilege check and schema introspection.

Everything here is a constant. Callers pick a template by name and bind parameters;
object names go in as parameters, never into the text.
"""

from __future__ import annotations

# Order matches ROLE_NAMES below.
ROLE_NAMES = (
    "sysadmin",
    "serveradmin",
    "securityadmin",
    "db_owner",
    "db_datawriter",
    "db_ddladmin",
    "db_securityadmin",
)
OBJECT_WRITE_PERMS = ("INSERT", "UPDATE", "DELETE", "ALTER", "CONTROL", "TAKE OWNERSHIP")

_HAS = ", ".join("HAS_PERMS_BY_NAME(?, 'OBJECT', ?)" for _ in OBJECT_WRITE_PERMS)

TEMPLATES: dict[str, str] = {
    "roles": (
        "SELECT IS_SRVROLEMEMBER('sysadmin'), IS_SRVROLEMEMBER('serveradmin'), "
        "IS_SRVROLEMEMBER('securityadmin'), IS_MEMBER('db_owner'), IS_MEMBER('db_datawriter'), "
        "IS_MEMBER('db_ddladmin'), IS_MEMBER('db_securityadmin')"
    ),
    "perms_server": "SELECT permission_name FROM sys.fn_my_permissions(NULL, 'SERVER')",
    "perms_database": "SELECT permission_name FROM sys.fn_my_permissions(NULL, 'DATABASE')",
    "perms_object": "SELECT permission_name FROM sys.fn_my_permissions(?, 'OBJECT')",
    "has_perms_object": f"SELECT {_HAS}",
    "server_info": ("SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(50)), DB_NAME()"),
    "columns": (
        "SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE, CHARACTER_MAXIMUM_LENGTH, NUMERIC_PRECISION, "
        "NUMERIC_SCALE, ORDINAL_POSITION, "
        "HAS_PERMS_BY_NAME(QUOTENAME(TABLE_SCHEMA) + '.' + QUOTENAME(TABLE_NAME), 'OBJECT', "
        "'SELECT', COLUMN_NAME, 'COLUMN') FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ? ORDER BY ORDINAL_POSITION"
    ),
    # INFORMATION_SCHEMA does not list synonyms. This gives the target of one, as `[s].[t]`.
    "synonym_base": "SELECT base_object_name FROM sys.synonyms WHERE object_id = OBJECT_ID(?)",
    # Write permissions granted to the account or to a database role it belongs to, on any
    # object or schema, not only the configured datasets. Rows are the permission, the class and
    # the securable's name.
    "granted_writes": (
        "SELECT p.permission_name, p.class_desc, "
        "COALESCE(OBJECT_SCHEMA_NAME(p.major_id) + '.' + OBJECT_NAME(p.major_id), "
        "CASE WHEN p.class = 3 THEN SCHEMA_NAME(p.major_id) END, DB_NAME()) "
        "FROM sys.database_permissions p WHERE p.state IN ('G', 'W') "
        "AND p.grantee_principal_id IN (SELECT USER_ID() UNION "
        "SELECT role_principal_id FROM sys.database_role_members WHERE member_principal_id = USER_ID())"
    ),
    # Columns that lead some index (the primary key's included). A sort or filter on any other
    # column of a big table reads the whole table.
    "indexed_columns": (
        "SELECT DISTINCT c.name FROM sys.index_columns ic "
        "JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id "
        "WHERE ic.object_id = OBJECT_ID(?) AND ic.key_ordinal = 1 AND ic.is_included_column = 0"
    ),
    "primary_key": (
        "SELECT k.COLUMN_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS t "
        "JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE k ON k.CONSTRAINT_NAME = t.CONSTRAINT_NAME "
        "AND k.CONSTRAINT_SCHEMA = t.CONSTRAINT_SCHEMA "
        "WHERE t.CONSTRAINT_TYPE = 'PRIMARY KEY' AND t.TABLE_SCHEMA = ? AND t.TABLE_NAME = ? "
        "ORDER BY k.ORDINAL_POSITION"
    ),
    "foreign_keys": (
        "SELECT fk.name, pc.name, rs.name, rt.name, rc.name FROM sys.foreign_keys fk "
        "JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id "
        "JOIN sys.tables pt ON pt.object_id = fk.parent_object_id "
        "JOIN sys.schemas ps ON ps.schema_id = pt.schema_id "
        "JOIN sys.columns pc ON pc.object_id = fkc.parent_object_id "
        "AND pc.column_id = fkc.parent_column_id "
        "JOIN sys.tables rt ON rt.object_id = fk.referenced_object_id "
        "JOIN sys.schemas rs ON rs.schema_id = rt.schema_id "
        "JOIN sys.columns rc ON rc.object_id = fkc.referenced_object_id "
        "AND rc.column_id = fkc.referenced_column_id "
        "WHERE ps.name = ? AND pt.name = ? ORDER BY fk.name, fkc.constraint_column_id"
    ),
    "row_estimate": (
        "SELECT SUM(p.rows) FROM sys.partitions p "
        "WHERE p.object_id = OBJECT_ID(?) AND p.index_id IN (0, 1)"
    ),
}
