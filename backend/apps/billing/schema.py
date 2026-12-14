from drf_spectacular.extensions import OpenApiAuthenticationExtension


class MockProviderScheme(OpenApiAuthenticationExtension):
    target_class = "apps.billing.authentication.ProviderAuthentication"
    name = "mockCallbackSignature"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "header",
            "name": "X-Mock-Signature",
            "description": "HMAC-SHA256(timestamp + '.' + raw body). Send X-Mock-Timestamp too.",
        }
