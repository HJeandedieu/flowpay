from django.db import migrations

SQL = """
CREATE FUNCTION cashwater_billing_immutable_row() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Immutable billing record' USING ERRCODE = '23514';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER billing_tariff_immutable BEFORE UPDATE OR DELETE ON billing_tariff
FOR EACH ROW EXECUTE FUNCTION cashwater_billing_immutable_row();
CREATE TRIGGER billing_ledger_immutable BEFORE UPDATE OR DELETE ON billing_ledgerentry
FOR EACH ROW EXECUTE FUNCTION cashwater_billing_immutable_row();

CREATE FUNCTION cashwater_payment_guard() RETURNS trigger AS $$
BEGIN
    IF ROW(NEW.id, NEW.provider_ref, NEW.customer_id, NEW.device_id, NEW.installation_id,
           NEW.tariff_id, NEW.amount_rwf, NEW.currency, NEW.volume_ml, NEW.idempotency_key,
           NEW.request_hash, NEW.created_at, NEW.expires_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.provider_ref, OLD.customer_id, OLD.device_id, OLD.installation_id,
           OLD.tariff_id, OLD.amount_rwf, OLD.currency, OLD.volume_ml, OLD.idempotency_key,
           OLD.request_hash, OLD.created_at, OLD.expires_at)
       OR (OLD.status <> 'pending' AND NEW.status <> OLD.status) THEN
        RAISE EXCEPTION 'Immutable quote or terminal payment state' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER billing_payment_guard BEFORE UPDATE ON billing_payment
FOR EACH ROW EXECUTE FUNCTION cashwater_payment_guard();

CREATE FUNCTION cashwater_grant_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Credit grant cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.payment_id, NEW.device_id, NEW.installation_id, NEW.sequence, NEW.amount_ml, NEW.issued_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.payment_id, OLD.device_id, OLD.installation_id, OLD.sequence, OLD.amount_ml, OLD.issued_at) THEN
        RAISE EXCEPTION 'Immutable grant identity' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER billing_grant_guard BEFORE UPDATE OR DELETE ON billing_creditgrant
FOR EACH ROW EXECUTE FUNCTION cashwater_grant_guard();
"""

REVERSE = """
DROP TRIGGER billing_grant_guard ON billing_creditgrant;
DROP FUNCTION cashwater_grant_guard();
DROP TRIGGER billing_payment_guard ON billing_payment;
DROP FUNCTION cashwater_payment_guard();
DROP TRIGGER billing_ledger_immutable ON billing_ledgerentry;
DROP TRIGGER billing_tariff_immutable ON billing_tariff;
DROP FUNCTION cashwater_billing_immutable_row();
"""


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
