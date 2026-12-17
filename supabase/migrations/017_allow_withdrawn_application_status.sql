begin;

-- Add withdrawn to the live status and the destination stage in the audit history.
-- The candidate endpoint writes both rows together after this migration commits.
do $migration$
declare
    stage_column record;
    stage_rule record;
    permits_withdrawn boolean;
begin
    for stage_column in
        select target.table_id,
               target.column_name,
               attribute.attnum,
               format_type(attribute.atttypid, attribute.atttypmod) as sql_type,
               column_type.typtype as type_kind,
               column_type.typname as type_name,
               type_schema.nspname as type_schema
        from (values
            ('hirewise.applications'::regclass, 'status'),
            ('hirewise.application_stage_history'::regclass, 'new_status')
        ) as target(table_id, column_name)
        left join pg_attribute as attribute
          on attribute.attrelid = target.table_id
         and attribute.attname = target.column_name
         and attribute.attnum > 0 and not attribute.attisdropped
        left join pg_type as column_type on column_type.oid = attribute.atttypid
        left join pg_namespace as type_schema on type_schema.oid = column_type.typnamespace
    loop
        if stage_column.attnum is null then
            raise exception 'Missing stage column %.%', stage_column.table_id, stage_column.column_name;
        elsif stage_column.type_kind = 'e' then
            execute format(
                'alter type %I.%I add value if not exists %L',
                stage_column.type_schema, stage_column.type_name, 'withdrawn'
            );
        elsif stage_column.type_schema = 'pg_catalog' and stage_column.type_name in ('text', 'varchar') then
            for stage_rule in
                select conname, conkey, convalidated, connoinherit,
                       pg_get_expr(conbin, conrelid) as expression
                from pg_constraint
                where conrelid = stage_column.table_id
                  and contype = 'c'
                  and stage_column.attnum = any(conkey)
            loop
                if cardinality(stage_rule.conkey) <> 1 then
                    raise exception 'Review multi-column stage constraint % on %',
                        stage_rule.conname, stage_column.table_id;
                end if;

                -- A PostgreSQL CHECK accepts true and null. Keep checks that already allow withdrawn.
                execute format(
                    'select (%s) is not false from (select %L::%s as %I) as candidate_stage',
                    stage_rule.expression, 'withdrawn', stage_column.sql_type, stage_column.column_name
                ) into permits_withdrawn;

                if not permits_withdrawn then
                    execute format(
                        'alter table %s drop constraint %I, add constraint %I check ((%s) or (%I::text = %L))%s%s',
                        stage_column.table_id, stage_rule.conname, stage_rule.conname,
                        stage_rule.expression, stage_column.column_name, 'withdrawn',
                        case when stage_rule.connoinherit then ' no inherit' else '' end,
                        case when stage_rule.convalidated then '' else ' not valid' end
                    );
                end if;
            end loop;
        else
            raise exception 'Review stage type % for %.%',
                stage_column.sql_type, stage_column.table_id, stage_column.column_name;
        end if;
    end loop;
end;
$migration$;

commit;
