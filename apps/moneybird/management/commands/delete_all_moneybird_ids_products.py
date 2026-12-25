from django.core.management import BaseCommand
from apps.moneybird.models import Product


class Command(BaseCommand):
    help = 'Clear Moneybird IDs from all products'

    def handle(self, *args, **options):
        products = Product.objects.exclude(moneybird_id='')
        count = products.count()

        if count == 0:
            self.stdout.write('All products already have an empty Moneybird ID.')
            return

        self.stdout.write(
            'This will clear the Moneybird ID from {} products.'.format(count)
        )
        self.stdout.write("Type 'YES' to continue: ", ending='')
        if input().strip().upper() != 'YES':
            self.stdout.write('Operation cancelled.')
            return

        updated_count = products.update(moneybird_id='')
        self.stdout.write(
            self.style.SUCCESS('Cleared Moneybird IDs from {} products.'.format(updated_count))
        )