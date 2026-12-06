.PHONY: demo gen-api-client check-api-client

demo:  ## synthetic world, API and web app in real mode (needs ELLA_DEV_TOKEN)
	scripts/demo.sh

gen-api-client:  ## regenerate the web client types from the API's OpenAPI document
	scripts/gen_api_client.sh

check-api-client:  ## fail if the generated client is stale
	scripts/gen_api_client.sh --check
