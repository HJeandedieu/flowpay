from django.db import migrations

TABLES = [
    "accounts_user",
    "devices_deviceevent",
    "billing_tariff",
    "billing_payment",
    "billing_creditgrant",
    "billing_providerevent",
    "operations_supplycommand",
    "operations_reconciliationaction",
    "incidents_incidentevent",
    "incidents_detectionrule",
    "portal_devicepolicy",
    "portal_branch",
]

SQL = """
CREATE FUNCTION flowpay_business_audit() RETURNS trigger AS $$
DECLARE
 n jsonb := to_jsonb(NEW); o jsonb := '{}'::jsonb;
 who uuid := nullif(current_setting('flowpay.actor',true),'')::uuid;
 role_name text := coalesce(current_setting('flowpay.actor_role',true),'');
 why text := coalesce(current_setting('flowpay.reason',true),'');
 branch_name text; meter text; act text; obj text; typ text := TG_TABLE_NAME;
 details jsonb := '{}'::jsonb;
BEGIN
 IF TG_OP='UPDATE' THEN o := to_jsonb(OLD); END IF;
 obj := coalesce(n->>'id',n->>'event_id',n->>'version',n->>'code');
 CASE TG_TABLE_NAME
 WHEN 'accounts_user' THEN
   IF TG_OP='UPDATE' AND ROW(n->'role',n->'is_active',n->'is_phone_verified',n->'branch_id') IS NOT DISTINCT FROM ROW(o->'role',o->'is_active',o->'is_phone_verified',o->'branch_id') THEN RETURN NEW; END IF;
   branch_name := n->>'branch_id'; act := 'account.'||lower(TG_OP);
   details := jsonb_build_object('role',n->'role','active',n->'is_active','verified',n->'is_phone_verified','previous_role',o->'role','previous_branch',o->'branch_id');
 WHEN 'devices_deviceevent' THEN
   meter := n->>'device_id'; who := coalesce(who,(n->>'actor_id')::uuid); act := 'device.'||(n->>'action'); why := n->>'reason'; obj := meter;
 WHEN 'billing_tariff' THEN
   who := coalesce(who,(n->>'created_by_id')::uuid); act := 'config.tariff_created'; why := n->>'reason';
   details := jsonb_build_object('version',n->'version','price_rwf_per_liter',n->'price_rwf_per_liter','effective_from',n->'effective_from');
 WHEN 'billing_payment' THEN
   IF TG_OP='UPDATE' AND ROW(n->'status',n->'fulfillment') IS NOT DISTINCT FROM ROW(o->'status',o->'fulfillment') THEN RETURN NEW; END IF;
   meter := n->>'device_id'; act := 'payment.'||lower(TG_OP);
   IF TG_OP='INSERT' THEN who := coalesce(who,(n->>'customer_id')::uuid); END IF;
   details := jsonb_build_object('status',n->'status','fulfillment',n->'fulfillment','amount_rwf',n->'amount_rwf','volume_ml',n->'volume_ml','tariff_version',n->'tariff_id');
 WHEN 'billing_creditgrant' THEN
   IF TG_OP='UPDATE' AND ROW(n->'state',n->'delivery_attempt',n->'applied_at') IS NOT DISTINCT FROM ROW(o->'state',o->'delivery_attempt',o->'applied_at') THEN RETURN NEW; END IF;
   meter := n->>'device_id'; act := 'grant.'||lower(TG_OP);
   details := jsonb_build_object('state',n->'state','sequence',n->'sequence','amount_ml',n->'amount_ml','payment_id',n->'payment_id');
 WHEN 'billing_providerevent' THEN
   IF TG_OP='UPDATE' AND ROW(n->'payment_id',n->'http_status',n->'error_code',n->'duplicate',n->'deliveries') IS NOT DISTINCT FROM ROW(o->'payment_id',o->'http_status',o->'error_code',o->'duplicate',o->'deliveries') THEN RETURN NEW; END IF;
   SELECT device_id INTO meter FROM billing_payment WHERE id=(n->>'payment_id')::uuid;
   act := 'payment.callback_recorded'; role_name := 'provider';
   details := jsonb_build_object('http_status',n->'http_status','error_code',n->'error_code','duplicate',n->'duplicate','deliveries',n->'deliveries');
 WHEN 'operations_supplycommand' THEN
   IF TG_OP='UPDATE' AND n->'state' IS NOT DISTINCT FROM o->'state' THEN RETURN NEW; END IF;
   meter := n->>'device_id'; act := 'command.'||(n->>'state'); why := n->>'reason';
   IF TG_OP='INSERT' THEN who := coalesce(who,(n->>'issuer_id')::uuid); END IF;
   details := jsonb_build_object('action',n->'action','sequence',n->'sequence','state',n->'state');
 WHEN 'operations_reconciliationaction' THEN
   meter := n->>'device_id'; who := coalesce(who,(n->>'actor_id')::uuid); act := 'reconciliation.'||(n->>'action'); why := n->>'reason';
   details := n->'outcome';
 WHEN 'incidents_incidentevent' THEN
   SELECT device_id INTO meter FROM incidents_incident WHERE id=(n->>'incident_id')::uuid;
   who := coalesce(who,(n->>'actor_id')::uuid); act := 'incident.'||(n->>'action'); obj := n->>'incident_id';
   IF n->>'action' NOT IN ('reported','evidence_added') THEN why := n->>'reason'; END IF;
   details := jsonb_build_object('event_id',n->'id','from_status',n->'from_status','to_status',n->'to_status');
 WHEN 'incidents_detectionrule' THEN
   who := coalesce(who,(n->>'created_by_id')::uuid); act := 'config.detection_rule_created'; why := n->>'reason';
   details := jsonb_build_object('version',n->'version','calibrated',n->'calibrated','effective_from',n->'effective_from');
 WHEN 'portal_devicepolicy' THEN
   IF TG_OP='UPDATE' AND n->'state' IS NOT DISTINCT FROM o->'state' THEN RETURN NEW; END IF;
   meter := n->>'device_id'; act := 'config.device_'||(n->>'state'); why := n->>'reason';
   IF TG_OP='INSERT' THEN who := coalesce(who,(n->>'created_by_id')::uuid); ELSIF n->>'state' IN ('applied','rejected') THEN role_name := 'device'; END IF;
   details := jsonb_build_object('sequence',n->'sequence','payload_hash',n->'payload_hash','state',n->'state');
 WHEN 'portal_branch' THEN
   branch_name := n->>'code'; act := 'branch.created'; details := jsonb_build_object('code',n->'code');
 ELSE RETURN NEW;
 END CASE;
 IF meter IS NOT NULL THEN SELECT branch_id INTO branch_name FROM devices_device WHERE meter_id=meter; details := details || jsonb_build_object('meter_id',meter); END IF;
 IF role_name='' AND who IS NOT NULL THEN SELECT role INTO role_name FROM accounts_user WHERE id=who; END IF;
 INSERT INTO portal_auditentry(branch_id,actor_id,actor_role,action,resource_type,resource_id,reason,outcome,data,created_at)
 VALUES(branch_name,who,coalesce(nullif(role_name,''),'system'),act,typ,obj,coalesce(why,''),'committed',coalesce(details,'{}'::jsonb),clock_timestamp());
 RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE FUNCTION flowpay_portal_immutable() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'Immutable audit or branch identity' USING ERRCODE='23514'; END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER portal_audit_immutable BEFORE UPDATE OR DELETE ON portal_auditentry FOR EACH ROW EXECUTE FUNCTION flowpay_portal_immutable();
CREATE TRIGGER portal_branch_immutable BEFORE UPDATE OR DELETE ON portal_branch FOR EACH ROW EXECUTE FUNCTION flowpay_portal_immutable();
CREATE FUNCTION flowpay_device_branch_guard() RETURNS trigger AS $$
BEGIN
 IF NEW.branch_id IS DISTINCT FROM OLD.branch_id THEN RAISE EXCEPTION 'Provision into the correct branch; device branch is immutable' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER device_branch_guard BEFORE UPDATE ON devices_device FOR EACH ROW EXECUTE FUNCTION flowpay_device_branch_guard();
CREATE FUNCTION flowpay_policy_guard() RETURNS trigger AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Device policy history is immutable' USING ERRCODE='23514'; END IF;
 IF ROW(NEW.id,NEW.device_id,NEW.installation_id,NEW.sequence,NEW.payload,NEW.payload_hash,NEW.created_by_id,NEW.created_at,NEW.effective_from,NEW.reason)
 IS DISTINCT FROM ROW(OLD.id,OLD.device_id,OLD.installation_id,OLD.sequence,OLD.payload,OLD.payload_hash,OLD.created_by_id,OLD.created_at,OLD.effective_from,OLD.reason)
 OR (OLD.state<>'pending' AND NEW.state<>OLD.state) THEN RAISE EXCEPTION 'Immutable device policy version or terminal state' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER portal_policy_guard BEFORE UPDATE OR DELETE ON portal_devicepolicy FOR EACH ROW EXECUTE FUNCTION flowpay_policy_guard();
""" + "\n".join(
    f"CREATE TRIGGER portal_capture_{table} AFTER INSERT OR UPDATE ON {table} FOR EACH ROW EXECUTE FUNCTION flowpay_business_audit();"
    for table in TABLES
)

REVERSE = (
    "\n".join(f"DROP TRIGGER portal_capture_{table} ON {table};" for table in TABLES)
    + """
DROP TRIGGER portal_policy_guard ON portal_devicepolicy;
DROP FUNCTION flowpay_policy_guard();
DROP TRIGGER device_branch_guard ON devices_device;
DROP FUNCTION flowpay_device_branch_guard();
DROP TRIGGER portal_audit_immutable ON portal_auditentry;
DROP TRIGGER portal_branch_immutable ON portal_branch;
DROP FUNCTION flowpay_portal_immutable();
DROP FUNCTION flowpay_business_audit();
"""
)


class Migration(migrations.Migration):
    dependencies = [
        ("portal", "0002_seed_branch"),
        ("accounts", "0003_user_branch"),
        ("devices", "0004_device_branch"),
        ("incidents", "0003_attachment_attachment_has_one_source_and_more"),
        ("operations", "0003_immutable_audit_receipts"),
    ]
    operations = [migrations.RunSQL(SQL, REVERSE)]
