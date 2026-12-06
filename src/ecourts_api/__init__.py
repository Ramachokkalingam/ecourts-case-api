"""eCourts case-status integration.

The package is split so each layer can be tested offline:

- registry: which portal endpoints exist and whether their responses are verified
- client: replays the portal's requests (session cookie, rotating app_token, captcha)
- adapter: the case search flow, which refuses to run on unverified endpoints in live mode
- handler: the AWS Lambda entry point behind API Gateway
"""

__version__ = "0.1.0"
