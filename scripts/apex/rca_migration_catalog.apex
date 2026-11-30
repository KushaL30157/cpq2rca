// Make migrated RCA products discoverable, so migrated quotes can be edited in the RCA UI.
// Puts every RCA product mapped from CPQ (Product2.Legacy_CPQ_Product__c != null) into one catalog category.
// Idempotent. After running, refresh the pricing and qualification decision tables (see docs/How-To.md).
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String catalogName = 'Migrated Products';
final String categoryName = 'Migrated Quote Products';

List<ProductCatalog> catalogs = [SELECT Id FROM ProductCatalog WHERE Name = :catalogName];
ProductCatalog catalog = catalogs.isEmpty() ? new ProductCatalog(Name = catalogName, CatalogType = 'Sales') : catalogs[0];
if (catalog.Id == null) { insert catalog; }

List<ProductCategory> categories = [SELECT Id FROM ProductCategory WHERE CatalogId = :catalog.Id AND Name = :categoryName];
ProductCategory category = categories.isEmpty()
    ? new ProductCategory(Name = categoryName, CatalogId = catalog.Id, IsNavigational = true)
    : categories[0];
if (category.Id == null) { insert category; }

Set<Id> assigned = new Set<Id>();
for (ProductCategoryProduct link : [SELECT ProductId FROM ProductCategoryProduct WHERE ProductCategoryId = :category.Id]) {
    assigned.add(link.ProductId);
}
List<ProductCategoryProduct> links = new List<ProductCategoryProduct>();
for (Product2 product : [SELECT Id FROM Product2 WHERE Legacy_CPQ_Product__c != null AND IsActive = true]) {
    if (!assigned.contains(product.Id)) {
        links.add(new ProductCategoryProduct(ProductCategoryId = category.Id, ProductId = product.Id));
    }
}
insert links;
System.debug(LoggingLevel.ERROR, 'Catalog ' + catalog.Id + ', category ' + category.Id + ', products added: ' + links.size()
    + ', total in category: ' + (assigned.size() + links.size()));
