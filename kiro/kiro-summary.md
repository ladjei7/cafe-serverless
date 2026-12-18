# Cafe Serverless Kiro – Deployment Summary

## Invoke URL

```
https://n7a48ffis9.execute-api.us-east-1.amazonaws.com
```

Pages:
- Home:          https://n7a48ffis9.execute-api.us-east-1.amazonaws.com/
- Menu:          https://n7a48ffis9.execute-api.us-east-1.amazonaws.com/menu
- Order History: https://n7a48ffis9.execute-api.us-east-1.amazonaws.com/history
- Place order:   POST https://n7a48ffis9.execute-api.us-east-1.amazonaws.com/order

---

## Resources Created

| Resource          | Name / ID                                                             |
|-------------------|-----------------------------------------------------------------------|
| IAM Role          | cafe-serverless-kiro-role  (AROAYAR5Y6QXHPNWPCEAP)                   |
| IAM Role ARN      | arn:aws:iam::<ACCOUNT_ID>:role/cafe-serverless-kiro-role              |
| DynamoDB Table 1  | cafe-products-kiro  (TableId: a7b5023a-7885-47d2-95f8-f952bf9e33de)  |
| DynamoDB Table 2  | cafe-orders-kiro    (TableId: 8f13e17c-fec2-4d87-82bb-3cfe5cc7c5fc)  |
| Lambda Function   | cafe-serverless-kiro                                                  |
| Lambda ARN        | arn:aws:lambda:us-east-1:<ACCOUNT_ID>:function:cafe-serverless-kiro  |
| HTTP API Name     | cafe-api-kiro                                                         |
| HTTP API ID       | n7a48ffis9                                                            |
| API Endpoint      | https://n7a48ffis9.execute-api.us-east-1.amazonaws.com               |
| API Integration   | ei7jlfh (AWS_PROXY, payload format 2.0)                               |
| API Route         | $default -> integrations/ei7jlfh                                      |
| API Stage         | $default (auto-deploy)                                                |

Region: us-east-1  
Account: <ACCOUNT_ID>

---

## Architecture

```
Customer Browser
      |
      v
Amazon API Gateway (HTTP API: cafe-api-kiro)
  - $default route -> all paths
  - Payload Format 2.0
      |
      v
AWS Lambda (cafe-serverless-kiro, Python 3.12, 256 MB, 10s timeout)
  - GET  /           -> Home page
  - GET  /menu       -> Menu page (reads products from DynamoDB)
  - POST /order      -> Process order, write to DynamoDB, show confirmation
  - GET  /history    -> Order history (newest first)
  - GET  /css/*      -> Serve static CSS (packaged in zip)
  - GET  /images/*   -> Serve images base64-encoded (packaged in zip)
      |
      v
Amazon DynamoDB (us-east-1, on-demand billing)
  - cafe-products-kiro  (pk: id Number)      – 9 menu items
  - cafe-orders-kiro    (pk: order_number N) – orders + counter item (order_number=0)
```

No EC2, RDS, S3, or load balancer used.

---

## IAM Role Policy

Managed policy attached: `arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole`

Inline policy `cafe-kiro-dynamodb-policy` (least privilege):
```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["dynamodb:GetItem","dynamodb:PutItem","dynamodb:UpdateItem","dynamodb:Scan"],
    "Resource": [
      "arn:aws:dynamodb:us-east-1:<ACCOUNT_ID>:table/cafe-products-kiro",
      "arn:aws:dynamodb:us-east-1:<ACCOUNT_ID>:table/cafe-orders-kiro"
    ]
  }]
}
```

---

## Files in This Workspace

```
serverless-kiro/
├── cafe.zip                  original PHP app (downloaded)
├── db.zip                    original DB scripts (downloaded)
├── cafe_src/                 extracted original PHP source (read-only reference)
├── db_src/                   extracted DB scripts (read-only reference)
├── function.zip              Lambda deployment package (~5.4 MB)
├── trust-policy.json         IAM trust policy for Lambda
├── inline-policy.json        IAM inline DynamoDB policy
├── seed/                     per-product JSON files used to seed products table
├── lambda/
│   ├── lambda_function.py    single Python 3.12 handler (all pages + static assets)
│   ├── css/
│   │   ├── styles.css        original styles (copied from cafe_src)
│   │   └── menu.css          original menu styles (copied from cafe_src)
│   └── images/               all 15 original images (copied from cafe_src)
└── kiro-summary.md           this file
```

---

## Commands Run

### Setup
```powershell
# Set region
aws configure set region us-east-1

# Download source
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/rclc/cafe-app/main/cafe.zip" -OutFile "cafe.zip"
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/rclc/cafe-app/main/db.zip"  -OutFile "db.zip"
Expand-Archive -Path cafe.zip -DestinationPath cafe_src -Force
Expand-Archive -Path db.zip   -DestinationPath db_src   -Force
```

### Build Lambda zip
```powershell
# Copy static assets into lambda/
Copy-Item -Recurse -Force cafe_src/cafe/css    lambda/css
Copy-Item -Recurse -Force cafe_src/cafe/images lambda/images

# Package from inside lambda/ so lambda_function.py is at zip root
cd lambda
Compress-Archive -Force -Path * -DestinationPath ../function.zip
```

### IAM Role
```powershell
aws iam create-role `
  --role-name cafe-serverless-kiro-role `
  --assume-role-policy-document file://trust-policy.json

aws iam attach-role-policy `
  --role-name cafe-serverless-kiro-role `
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole

aws iam put-role-policy `
  --role-name cafe-serverless-kiro-role `
  --policy-name cafe-kiro-dynamodb-policy `
  --policy-document file://inline-policy.json
```

### DynamoDB Tables
```powershell
aws dynamodb create-table `
  --table-name cafe-products-kiro `
  --attribute-definitions AttributeName=id,AttributeType=N `
  --key-schema AttributeName=id,KeyType=HASH `
  --billing-mode PAY_PER_REQUEST

aws dynamodb create-table `
  --table-name cafe-orders-kiro `
  --attribute-definitions AttributeName=order_number,AttributeType=N `
  --key-schema AttributeName=order_number,KeyType=HASH `
  --billing-mode PAY_PER_REQUEST

aws dynamodb wait table-exists --table-name cafe-products-kiro
aws dynamodb wait table-exists --table-name cafe-orders-kiro
```

### Seed Products (9 items, one JSON file each to avoid shell quoting issues)
```powershell
# Example for product 1:
# seed/product1.json = {"id":{"N":"1"},"product_name":{"S":"Croissant"},...}
aws dynamodb put-item --table-name cafe-products-kiro --item "file://seed/product1.json"
# ... repeated for products 2-9
```

### Lambda Function
```powershell
Start-Sleep -Seconds 10   # wait for IAM role propagation

aws lambda create-function `
  --function-name cafe-serverless-kiro `
  --runtime python3.12 `
  --role arn:aws:iam::<ACCOUNT_ID>:role/cafe-serverless-kiro-role `
  --handler lambda_function.lambda_handler `
  --zip-file fileb://function.zip `
  --timeout 10 `
  --memory-size 256

aws lambda wait function-active --function-name cafe-serverless-kiro
```

### API Gateway
```powershell
# Create HTTP API
aws apigatewayv2 create-api `
  --name cafe-api-kiro `
  --protocol-type HTTP
# -> ApiId: n7a48ffis9

# Create Lambda integration (payload format 2.0)
aws apigatewayv2 create-integration `
  --api-id n7a48ffis9 `
  --integration-type AWS_PROXY `
  --integration-uri arn:aws:lambda:us-east-1:<ACCOUNT_ID>:function:cafe-serverless-kiro `
  --payload-format-version 2.0
# -> IntegrationId: ei7jlfh

# Create $default route
aws apigatewayv2 create-route `
  --api-id n7a48ffis9 `
  --route-key '$default' `
  --target "integrations/ei7jlfh"

# Create auto-deploy stage
aws apigatewayv2 create-stage `
  --api-id n7a48ffis9 `
  --stage-name '$default' `
  --auto-deploy

# Grant invoke permission
aws lambda add-permission `
  --function-name cafe-serverless-kiro `
  --statement-id apigw-invoke-kiro `
  --action lambda:InvokeFunction `
  --principal apigateway.amazonaws.com `
  --source-arn "arn:aws:execute-api:us-east-1:<ACCOUNT_ID>:n7a48ffis9/*"
```

### Verification
```powershell
# Lambda config
aws lambda get-function-configuration --function-name cafe-serverless-kiro

# API and routes
aws apigatewayv2 get-api --api-id n7a48ffis9
aws apigatewayv2 get-routes --api-id n7a48ffis9

# Tables
aws dynamodb describe-table --table-name cafe-products-kiro
aws dynamodb describe-table --table-name cafe-orders-kiro
aws dynamodb scan --table-name cafe-products-kiro --select COUNT

# HTTP 200 home
Invoke-WebRequest -Uri "https://n7a48ffis9.execute-api.us-east-1.amazonaws.com/"     -UseBasicParsing

# HTTP 200 menu
Invoke-WebRequest -Uri "https://n7a48ffis9.execute-api.us-east-1.amazonaws.com/menu" -UseBasicParsing

# POST order: 2 Croissants + 1 Coffee
Invoke-WebRequest -Uri "https://n7a48ffis9.execute-api.us-east-1.amazonaws.com/order" `
  -Method POST `
  -ContentType "application/x-www-form-urlencoded" `
  -Body "productId%5B%5D=1&quantity%5B%5D=2&productId%5B%5D=7&quantity%5B%5D=1" `
  -UseBasicParsing

# Scan orders table
aws dynamodb scan --table-name cafe-orders-kiro

# Order history page
Invoke-WebRequest -Uri "https://n7a48ffis9.execute-api.us-east-1.amazonaws.com/history" -UseBasicParsing
```

---

## Errors Encountered and Fixes

### Error 1: PowerShell inline JSON quoting
**Command:** `aws dynamodb put-item --item "{...}"` with backtick-escaped quotes in PowerShell  
**Error:** `Invalid JSON: Expecting property name enclosed in double quotes` – PowerShell was stripping the quotes, producing `{id:{N:1},...}`.  
**Fix:** Wrote each product as a separate `.json` file and passed `file://path` to the CLI.

### Error 2: UTF-8 BOM in PowerShell-written JSON files
**Command:** `$json | Out-File -Encoding utf8 -FilePath $file`  
**Error:** `Expected: '=', received: '?'` – `Out-File -Encoding utf8` in Windows PowerShell writes a UTF-8 BOM, which the AWS CLI cannot parse.  
**Fix:** Used `[System.IO.File]::WriteAllText($file, $json, [System.Text.UTF8Encoding]::new($false))` to write BOM-free UTF-8.

---

## Verification Results Summary

| Check | Result |
|-------|--------|
| Lambda: runtime=python3.12, timeout=10s, memory=256MB | ✅ Confirmed |
| API: cafe-api-kiro, protocol=HTTP, $default route | ✅ Confirmed |
| cafe-products-kiro: ACTIVE, PAY_PER_REQUEST, 9 items | ✅ Confirmed |
| cafe-orders-kiro: ACTIVE, PAY_PER_REQUEST | ✅ Confirmed |
| GET / → HTTP 200, HTML home page | ✅ Confirmed |
| GET /menu → HTTP 200, HTML menu with 9 products | ✅ Confirmed |
| POST /order (2 Croissants + 1 Coffee) → Order #1, $6.00 | ✅ Confirmed |
| Scan cafe-orders-kiro → Order #1 with 2 line items | ✅ Confirmed |
| GET /history → Order #1 shown with Croissant×2 + Coffee×1 | ✅ Confirmed |
| Original resources untouched (cafe-products, cafe-orders, cafe-serverless, cafe-api) | ✅ Confirmed |
