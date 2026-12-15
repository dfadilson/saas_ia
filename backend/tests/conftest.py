import os

# Synthetic-only settings keep test imports independent of any developer .env.
os.environ["APP_ENV"] = "test"
os.environ["SUPABASE_URL"] = "https://unit-test.supabase.invalid"
os.environ["SUPABASE_ANON_KEY"] = "unit-test-anon-key"
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = "unit-test-service-role-key"
os.environ["SUPABASE_JWT_SECRET"] = "unit-test-signing-secret-not-for-use"
os.environ["CORS_ORIGINS"] = "http://testserver"
