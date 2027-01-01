# Downloads the official Olist dataset (pinned version + checksum), converts it to
# the five df_*.csv files the app expects, validates them, then installs to data/train.
#
#   powershell -ExecutionPolicy Bypass -File scripts\fetch_data.ps1
#
# Nothing in data/train is replaced unless every check passes. See data/README.md.
param([switch]$Force)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # makes Invoke-WebRequest fast on PS 5.1

$url  = 'https://www.kaggle.com/api/v1/datasets/download/olistbr/brazilian-ecommerce?datasetVersionNumber=2'
$hash = '967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784'
$root    = Split-Path $PSScriptRoot -Parent
$rawDir  = Join-Path $root 'data\raw'
$zip     = Join-Path $rawDir 'olist_v2.zip'
$csvDir  = Join-Path $rawDir 'olist'
$stage   = Join-Path $rawDir 'staging'
$target  = Join-Path $root 'data\train'

if ((Test-Path (Join-Path $target 'df_Orders.csv')) -and -not $Force) {
    Write-Output "data/train already populated. Use -Force to rebuild."; exit 0
}
foreach ($dir in $rawDir, $csvDir, $stage, $target) {
    New-Item -ItemType Directory -Force $dir | Out-Null
}

if (-not (Test-Path $zip)) {
    Write-Output 'Downloading Olist dataset (about 43 MB)...'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest $url -OutFile $zip -UseBasicParsing
}
$actual = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
if ($actual -ne $hash) { throw "Checksum mismatch for $zip`nexpected $hash`nactual   $actual" }
Expand-Archive $zip $csvDir -Force

function Read-Table($name) { Import-Csv (Join-Path $csvDir "$name.csv") -Encoding UTF8 }
function Write-Table($rows, $name) {
    # UTF-8 without BOM, which Export-Csv cannot do on PowerShell 5.1
    $text = [string[]]($rows | ConvertTo-Csv -NoTypeInformation)
    [IO.File]::WriteAllLines((Join-Path $stage $name), $text, (New-Object Text.UTF8Encoding $false))
}
function Assert-True($condition, $message) {
    if (-not $condition) { throw "FAILED: $message" }
    Write-Output "  ok  $message"
}

Write-Output 'Converting...'
$english = @{
    # Missing from Olist's own translation table
    'pc_gamer' = 'gaming_pc'
    'portateis_cozinha_e_preparadores_de_alimentos' = 'portable_kitchen_and_food_preparators'
}
Read-Table 'product_category_name_translation' | ForEach-Object {
    $english[$_.product_category_name] = $_.product_category_name_english
}
$customers = Read-Table 'olist_customers_dataset'
$payments  = Read-Table 'olist_order_payments_dataset'
$orders = Read-Table 'olist_orders_dataset' | Select-Object order_id, customer_id, order_status,
    order_purchase_timestamp, order_approved_at, order_delivered_carrier_date,
    @{n = 'order_delivered_timestamp'; e = { $_.order_delivered_customer_date } },
    order_estimated_delivery_date
$items = Read-Table 'olist_order_items_dataset' | Select-Object order_id, order_item_id, product_id,
    seller_id, shipping_limit_date, price, @{n = 'shipping_charges'; e = { $_.freight_value } }
# Blank categories stay blank: a missing value is not a category.
$products = Read-Table 'olist_products_dataset' | Select-Object product_id,
    @{n = 'product_category_name'; e = {
        if ($_.product_category_name) { $english[$_.product_category_name] } else { '' } } },
    product_weight_g, product_length_cm, product_height_cm, product_width_cm

Write-Output 'Validating...'
$orderIds = @{}; foreach ($r in $orders) { $orderIds[$r.order_id] = 1 }
$productIds = @{}; foreach ($r in $products) { $productIds[$r.product_id] = 1 }
$customerIds = @{}; foreach ($r in $customers) { $customerIds[$r.customer_id] = 1 }
$nullSource = @(Read-Table 'olist_products_dataset' | Where-Object { -not $_.product_category_name }).Count
$nullOut = @($products | Where-Object { -not $_.product_category_name }).Count

Assert-True ($orders.Count -eq 99441)    'orders: 99,441 rows'
Assert-True ($items.Count -eq 112650)    'order items: 112,650 rows'
Assert-True ($payments.Count -eq 103886) 'payments: 103,886 rows'
Assert-True ($products.Count -eq 32951)  'products: 32,951 rows'
Assert-True ($customers.Count -eq 99441) 'customers: 99,441 rows'
Assert-True ($orderIds.Count -eq $orders.Count)       'order_id is unique'
Assert-True ($productIds.Count -eq $products.Count)   'product_id is unique (joins cannot fan out)'
Assert-True ($customerIds.Count -eq $customers.Count) 'customer_id is unique'
Assert-True (@($items | Where-Object { -not $orderIds.ContainsKey($_.order_id) }).Count -eq 0) 'every item has an order'
Assert-True (@($items | Where-Object { -not $productIds.ContainsKey($_.product_id) }).Count -eq 0) 'every item has a product'
Assert-True (@($payments | Where-Object { -not $orderIds.ContainsKey($_.order_id) }).Count -eq 0) 'every payment has an order'
Assert-True (@($orders | Where-Object { -not $customerIds.ContainsKey($_.customer_id) }).Count -eq 0) 'every order has a customer'
Assert-True ($nullOut -eq $nullSource) "every non-blank category translated ($nullSource blank in source)"

Write-Table $customers 'df_Customers.csv'
Write-Table $orders    'df_Orders.csv'
Write-Table $items     'df_OrderItems.csv'
Write-Table $payments  'df_Payments.csv'
Write-Table $products  'df_Products.csv'
Move-Item (Join-Path $stage 'df_*.csv') $target -Force
Remove-Item $stage -Recurse -Force
Write-Output "Done: five files installed in $target"
