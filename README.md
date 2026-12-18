# Serverless Cafe App

The rclc/cafe-app (PHP on EC2 with MySQL on RDS) converted to a serverless design:

    Customer -> Amazon API Gateway (HTTP API) -> AWS Lambda (Python 3.12) -> Amazon DynamoDB

Two implementations are in this repository:

1. **Primary implementation** (repository root): built by hand in the AWS Management Console.
2. **AI agent implementation** (`kiro/`): built by Kiro CLI from a single prompt, using separate `-kiro` resources.

## Primary implementation
- `lambda_function.py`   Lambda handler. Serves the Home, Menu, Order Confirmation and Order History pages, plus CSS and images.
- `static/`              Style sheets and images from the original app, packaged inside the function zip.
- `products-seed.json`   The 9 menu items for the `cafe-products` table (`aws dynamodb batch-write-item`).
- `iam-policy.json`      Least-privilege DynamoDB policy for the function's execution role.
- `tests/test_local.py`  Local test against a mocked DynamoDB (`pip install boto3 "moto[dynamodb]"`, then `python tests/test_local.py`).

### DynamoDB tables
| Table | Partition key | Contents |
|---|---|---|
| `cafe-products` | `id` (Number) | Menu items (name, description, price, group, image) |
| `cafe-orders` | `order_number` (Number) | One item per order with its line items embedded. Item `order_number = 0` is the atomic order counter. |

### Lambda environment variables (all optional)
`PRODUCTS_TABLE` (cafe-products), `ORDERS_TABLE` (cafe-orders), `CURRENCY` ($), `TIME_ZONE` (America/New_York), `SHOW_SERVER_INFO` (false)

### Routes
`GET /` home, `GET /menu`, `POST /order`, `GET /orders`, `GET /css/*`, `GET /images/*`

### Build the deployment package
Run from the repository root, then upload the zip to the Lambda function:

    zip -r cafe-serverless.zip lambda_function.py static

## AI agent implementation (`kiro/`)
- `kiro/lambda_function.py`  Lambda code written by Kiro CLI.
- `kiro/kiro-summary.md`     Kiro's deployment summary: resources, every command it ran, errors and fixes. The AWS account ID is replaced with `<ACCOUNT_ID>`.
- Its routes are the same, except order history is `GET /history`.
- To package it, put `kiro/lambda_function.py` in a folder with `static/css` as `css/` and `static/images` as `images/`, then zip the folder contents.

## Clean up
All resources were deleted after the assignment was submitted.
