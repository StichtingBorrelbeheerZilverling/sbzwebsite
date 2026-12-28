from datetime import datetime

from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.urls import reverse_lazy
from django.views.generic import FormView, ListView, DeleteView, CreateView, UpdateView, View
from django.views.generic.base import RedirectView
from django.views.generic.detail import DetailView
from django.db.models import Q
from django.db.models.deletion import ProtectedError

from apps.moneybird.forms import CustomerForm, FileForm, OrderForm, ProductForm, ProductTypeForm, ConceptOrderDrinkForm, ConceptOrderDrinkLineForm
from apps.moneybird.tools_moneybird import Moneybird
from apps.moneybird.exceptions import MoneybirdAPIException, MoneybirdNotFoundException, MoneybirdRateLimitExceededException, MoneybirdAccountLimitReachedException
from apps.moneybird.models import Settings, Customer, Product, ProductType, ConceptOrder, ConceptOrderDrink, ConceptOrderDrinkLine


class Index(LoginRequiredMixin, ListView):
    queryset = ConceptOrder.objects.all().prefetch_related('conceptorderdrink_set')

    def get_context_data(self, **kwargs):
        context = super(Index, self).get_context_data(**kwargs)

        context['create_order_form'] = FileForm()
        context['create_order'] = OrderForm()

        # Only show unmapped products and product types used by pending concept orders
        pending_orders = ConceptOrder.objects.all()
        pending_product_ids = ConceptOrderDrinkLine.objects.filter(
            drink__order__in=pending_orders
        ).values_list('product_id', flat=True)

        # New products are those in the pending concept orders without product type or Moneybird ID
        context['new_products'] = Product.objects.filter(
            pk__in=pending_product_ids
        ).filter(
            Q(product_type__isnull=True) |
            Q(moneybird_id__isnull=True) |
            Q(moneybird_id__exact="")
        ).distinct()

        # New product types are those in the pending concept orders without Moneybird Ledger Account ID
        context['new_product_types'] = ProductType.objects.filter(
            pk__in=Product.objects.filter(pk__in=pending_product_ids).values_list('product_type_id', flat=True)
        ).filter(
            Q(ledger_account_id__isnull=True) |
            Q(ledger_account_id__exact="")
        ).distinct()

        # Only customers belonging to pending concept orders are editable on the index page
        context['customer_list'] = Customer.objects.filter(
            pk__in=pending_orders.values('customer_id')
        ).distinct()

        for customer in context['customer_list']:
            customer.edit_form = CustomerForm(instance=customer)
        for product in context['new_products']:
            product.edit_form = ProductForm(instance=product)
        for product_type in context['new_product_types']:
            product_type.edit_form = ProductTypeForm(instance=product_type)

        return context


class SaveAuthCode(LoginRequiredMixin, RedirectView):
    # Saving the OAuth Callback authorization code
    def dispatch(self, request, *args, **kwargs):
        if 'code' in request.GET and request.GET['code']:
            Settings.set('auth_code', request.GET['code'])
        return super(SaveAuthCode, self).dispatch(request, *args, **kwargs)

    def get_redirect_url(self, *args, **kwargs):
        return reverse('moneybird:index')


class ConceptOrderView(LoginRequiredMixin, DetailView):
    queryset = ConceptOrder.objects.all().prefetch_related('conceptorderdrink_set',
                                                           'conceptorderdrink_set__conceptorderdrinkline_set',
                                                           'conceptorderdrink_set__conceptorderdrinkline_set__product')

    def dispatch(self, request, *args, **kwargs):
        return super(ConceptOrderView, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super(ConceptOrderView, self).get_context_data(**kwargs)

        context['drink_create_form'] = ConceptOrderDrinkForm()

        for drink in context['object'].conceptorderdrink_set.all():
            drink.edit_form = ConceptOrderDrinkForm(instance=drink)
            drink.line_create_form = ConceptOrderDrinkLineForm()
            drink.line_create_form.html_id = "ConceptOrderDrinkLine-" + str(drink.pk)

            for line in drink.conceptorderdrinkline_set.all():
                line.edit_form = ConceptOrderDrinkLineForm(instance=line)

        return context


class ConceptOrderDrinkCreateView(LoginRequiredMixin, CreateView):
    model = ConceptOrderDrink
    form_class = ConceptOrderDrinkForm
    template_name = 'moneybird/forms/conceptorderdrink_form.html'
    
    def dispatch(self, request, *args, **kwargs):
        self.order = get_object_or_404(ConceptOrder, pk=self.kwargs['pk'])
        return super(ConceptOrderDrinkCreateView, self).dispatch(request, *args, **kwargs)
    
    def get_context_data(self, **kwargs):
        ctx = super(ConceptOrderDrinkCreateView, self).get_context_data(**kwargs)
        ctx['order'] = self.order
        return ctx

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.order = self.order
        self.object.save()
        return super(ConceptOrderDrinkCreateView, self).form_valid(form)

    def get_success_url(self):
        return reverse('moneybird:order_view', kwargs={'pk': self.object.order.pk})


class ConceptOrderDrinkEditView(LoginRequiredMixin, UpdateView):
    model = ConceptOrderDrink
    form_class = ConceptOrderDrinkForm
    template_name = 'moneybird/forms/conceptorderdrink_form.html'

    def get_context_data(self, **kwargs):
        ctx = super(ConceptOrderDrinkEditView, self).get_context_data(**kwargs)
        ctx['order'] = self.object.order
        return ctx

    def get_success_url(self):
        return reverse('moneybird:order_view', kwargs={'pk': self.object.order.pk})


class ConceptOrderDrinkDeleteView(LoginRequiredMixin, DeleteView):
    model = ConceptOrderDrink
    template_name = 'moneybird/forms/conceptorderdrink_confirm_delete.html'


    def get_success_url(self):
        return reverse('moneybird:order_view', kwargs={'pk': self.object.order.pk})


class ConceptOrderDrinkLineCreateView(LoginRequiredMixin, CreateView):
    model = ConceptOrderDrinkLine
    form_class = ConceptOrderDrinkLineForm
    template_name = 'moneybird/forms/conceptorderdrinkline_form.html'

    def dispatch(self, request, *args, **kwargs):
        self.drink = get_object_or_404(ConceptOrderDrink, pk=self.kwargs['pk'])
        return super(ConceptOrderDrinkLineCreateView, self).dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super(ConceptOrderDrinkLineCreateView, self).get_context_data(**kwargs)
        ctx['drink'] = self.drink
        return ctx

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.drink = self.drink
        self.object.save()
        return super(ConceptOrderDrinkLineCreateView, self).form_valid(form)

    def get_success_url(self):
        return reverse('moneybird:order_view', kwargs={'pk': self.object.drink.order.pk})


class ConceptOrderDrinkLineEditView(LoginRequiredMixin, UpdateView):
    model = ConceptOrderDrinkLine
    form_class = ConceptOrderDrinkLineForm
    template_name = 'moneybird/forms/conceptorderdrinkline_form.html'

    def get_context_data(self, **kwargs):
        ctx = super(ConceptOrderDrinkLineEditView, self).get_context_data(**kwargs)
        ctx['drink'] = self.object.drink
        return ctx

    def get_success_url(self):
        return reverse('moneybird:order_view', kwargs={'pk': self.object.drink.order.pk})


class ConceptOrderDrinkLineDeleteView(LoginRequiredMixin, DeleteView):
    model = ConceptOrderDrinkLine
    template_name = 'moneybird/forms/conceptorderdrinkline_confirm_delete.html'

    def get_success_url(self):
        return reverse('moneybird:order_view', kwargs={'pk': self.object.drink.order.pk})


class OrdersCreateFromFile(LoginRequiredMixin, FormView):
    form_class = FileForm
    template_name = 'moneybird/forms/file_upload.html'
    success_url = reverse_lazy('moneybird:index')

    # Adding missing customers and products to the database from file
    def _create_missing_objects(self, request, data):
        for customer in data['drinks'].keys():
            if not Customer.objects.filter(alexia_name=customer).exists():
                customer_obj = Customer()
                customer_obj.alexia_name = customer
                customer_obj.save()

        for product_id, product_name in data['products'].items():
            product_obj = Product.objects.filter(alexia_id=product_id).first()

            # If the product does not exist, we add it to the DB
            if product_obj is None:
                product_obj = Product()
                product_obj.alexia_id = product_id
                product_obj.alexia_name = product_name
                product_obj.save()

            # If the product already exists, we only update the name
            else:
                if product_obj.alexia_name != product_name:
                    messages.warning(request, "Name of product {} was changed to {}.".format(product_obj.alexia_name, product_name))
                    product_obj.alexia_name = product_name
                    product_obj.save()


    def form_valid(self, form):
        data = form.cleaned_json

        self._create_missing_objects(self.request, data)

        for customer_name, drinks in data['drinks'].items():
            order = ConceptOrder()
            order.customer = Customer.objects.get(alexia_name=customer_name)
            order.date = datetime.now()
            order.save()

            for drink in drinks:
                order_drink = ConceptOrderDrink()
                order_drink.order = order
                order_drink.date = datetime.strptime(drink['date'], '%d-%m-%Y')
                order_drink.name = drink['drink_name']

                for i, location in enumerate(drink['location']):
                    order_drink.locations += location
                    if i != len(drink['location']) - 1:
                        order_drink.locations += ", "

                order_drink.save()

                for product_id, quantity in drink['products'].items():
                    order_drink_line = ConceptOrderDrinkLine()
                    order_drink_line.drink = order_drink
                    order_drink_line.product = Product.objects.get(alexia_id=product_id)
                    order_drink_line.amount = quantity
                    order_drink_line.save()

        return super(OrdersCreateFromFile, self).form_valid(form)


class OrderCreate(LoginRequiredMixin, FormView):
    # View to create an order manually
    model = ConceptOrder
    form_class = OrderForm
    template_name = 'moneybird/forms/conceptorder_form.html'

    def form_valid(self, form):
        customer = form.cleaned_data['customer']

        order = ConceptOrder()
        order.customer = Customer.objects.get(alexia_name=customer)
        order.date = datetime.now()
        order.save()

        return redirect('moneybird:index')


class OrdersSendAllView(LoginRequiredMixin, View):
    def post(self, request):
        return OrdersSendSelectedView.post(self, request, send_all=True)


class OrdersSendSelectedView(LoginRequiredMixin, View):
    def post(self, request, send_all=False):
        if send_all:
            selected_orders = ConceptOrder.objects.values_list('pk', flat=True)
        else:
            selected_orders = request.POST.getlist("selected_orders")

        if len(selected_orders) == 0:
            messages.warning(request, "No orders selected.")
            return redirect('moneybird:index')

        moneybird, do_redirect = Moneybird.instantiate_or_redirect(request)
        if do_redirect: return do_redirect

        try:
            orders = ConceptOrder.objects.filter(id__in=selected_orders)

            # Creating missing customers and products in Moneybird
            moneybird.create_missing_customers(request, orders)
            moneybird.create_missing_products(request, orders)

        except MoneybirdAPIException as e:
            if isinstance(e, MoneybirdRateLimitExceededException):
                messages.error(request, "Rate limit exceeded, try again after {} seconds.".format(e.response.headers['RateLimit-Remaining']))
            else:
                messages.error(request, "Failed to create missing customers or products in Moneybird: {}: {}".format(e, e.response.text))

        else:
            for order in orders:
                if order.conceptorderdrink_set.count() == 0:
                    messages.warning(request, "Order for {} has no drinks and will be skipped.".format(order.customer.alexia_name))
                    continue

                try:
                    # Create the invoice in Moneybird for the order
                    moneybird_order = order.as_moneybird()
                    moneybird.create_invoice(moneybird_order)

                except MoneybirdAPIException as e:
                    if isinstance(e, MoneybirdRateLimitExceededException):
                        messages.error(request, "Rate limit exceeded, try again after {} seconds.".format(e.response.headers['RateLimit-Remaining']))
                    elif isinstance(e, MoneybirdAccountLimitReachedException):
                        messages.error(request, "Failed to create invoice for {}. Invoice limit reached.".format(order.customer.alexia_name))
                    else:
                        messages.error(request, "Failed to create invoice for {}: {}".format(order.customer.alexia_name, e.response.text))

                else:
                    messages.success(request, "Invoice created successfully for {}.".format(order.customer.alexia_name))
                    order.delete()

        return redirect('moneybird:index')


class ConceptOrderDelete(LoginRequiredMixin, DeleteView):
    model = ConceptOrder
    template_name = 'moneybird/forms/conceptorder_confirm_delete.html'
    success_url = reverse_lazy('moneybird:index')


class CustomerUpdate(LoginRequiredMixin, UpdateView):
    model = Customer
    form_class = CustomerForm
    template_name = 'moneybird/forms/customer_form.html'
    success_url = reverse_lazy('moneybird:index')


class Products(LoginRequiredMixin, ListView):
    model = Product
    ordering = ['alexia_id']

    def get_context_data(self, **kwargs):
        ctx = super(Products, self).get_context_data(**kwargs)

        ctx['create_form'] = ProductForm()

        for product in ctx['product_list']:
            product.edit_form = ProductForm(instance=product)

        return ctx


class ProductCreate(LoginRequiredMixin, CreateView):
    model = Product
    form_class = ProductForm
    template_name = 'moneybird/forms/product_form.html'
    success_url = reverse_lazy('moneybird:products')


class ProductUpdate(LoginRequiredMixin, View):
    model = Product
    form_class = ProductForm
    template_name = 'moneybird/forms/product_form.html'
    success_url = reverse_lazy('moneybird:products')

    def get_success_url(self, request):
        # Success URL is originating URL
        return request.META.get('HTTP_REFERER') or self.success_url

    def post(self, request, *args, **kwargs):
        form = self.form_class(request.POST, instance=self.model.objects.get(pk=self.kwargs['pk']))

        if form.is_valid():
            old_product = Product.objects.get(pk=self.kwargs['pk'])
            old_name  = old_product.alexia_name
            old_type = old_product.product_type
            old_mb_id = old_product.moneybird_id

            product = form.instance
            new_name = product.alexia_name
            new_type = product.product_type
            new_mb_id = product.moneybird_id
            price = form.cleaned_data["price"]

            # Only update Moneybird if product name, type, moneybird_id, or price has changed
            if (old_name == new_name) and (old_type == new_type) and (old_mb_id == new_mb_id) and (price is None):
                form.save()
                return redirect(self.get_success_url(request))


            moneybird, do_redirect = Moneybird.instantiate_or_redirect(request)
            if do_redirect: return do_redirect

            sync_failed = False

            try:
                if new_mb_id:
                    try:
                        moneybird.update_product(new_mb_id, product.as_moneybird_dict(None if price is None else price))
                        messages.success(request, "Product {} updated successfully in Moneybird.".format(product.alexia_name))
                    except MoneybirdNotFoundException:
                        # If product does not exist, remove the existing ID and create a new product
                        messages.error(request, "Moneybird Product does not exist for product {}.".format(product.alexia_name))
                        product.moneybird_id = ""
                        moneybird.create_missing_product(product, 0 if price is None else price)
                        messages.success(request, "Product {} created successfully in Moneybird.".format(product.alexia_name))

                else:
                    # If no Moneybird ID was filled in, create a new product
                    moneybird.create_missing_product(product, 0 if price is None else price)
                    messages.success(request, "Product {} created successfully in Moneybird.".format(product.alexia_name))

            except MoneybirdAPIException as e:
                if isinstance(e, MoneybirdRateLimitExceededException):
                    messages.error(request, "Rate limit exceeded, try again after {} seconds.".format(e.response.headers['RateLimit-Remaining']))
                else:
                    messages.error(request, "Failed to update product in Moneybird: {}: {}".format(e, e.response.text))
                sync_failed = True

            # Only actually save when Moneybird has succesfully updated the product
            if not sync_failed:
                form.save()

            return redirect(self.get_success_url(request))

        else:
            return render(request, self.template_name, {'form': form})
        

class ProductDelete(LoginRequiredMixin, DeleteView):
    model = Product
    template_name = 'moneybird/forms/product_confirm_delete.html'
    success_url = reverse_lazy('moneybird:products')

    def post(self, request, *args, **kwargs):
        try:
            return super(ProductDelete, self).post(request, *args, **kwargs)
        except ProtectedError:
            messages.error(request, "Cannot delete this product because it is still used by one or more concept order lines.")
            return redirect('moneybird:products')


class ProductTypes(LoginRequiredMixin, ListView):
    model = ProductType
    ordering = ['name']
    context_object_name = "product_type_list"
    template_name = "moneybird/product_type_list.html"

    def get_context_data(self, **kwargs):
        ctx = super(ProductTypes, self).get_context_data(**kwargs)

        ctx['create_form'] = ProductTypeForm()

        for product_type in ctx['product_type_list']:
            product_type.edit_form = ProductTypeForm(instance=product_type)

        return ctx


class ProductTypeCreate(LoginRequiredMixin, CreateView):
    model = ProductType
    form_class = ProductTypeForm
    template_name = 'moneybird/forms/product_type_form.html'
    success_url = reverse_lazy('moneybird:product_types')


class ProductTypeUpdate(LoginRequiredMixin, UpdateView):
    model = ProductType
    form_class = ProductTypeForm
    template_name = 'moneybird/forms/product_type_form.html'
    success_url = reverse_lazy('moneybird:product_types')

    def post(self, request, *args, **kwargs):
        form = self.form_class(request.POST, instance=self.model.objects.get(pk=self.kwargs['pk']))

        if form.is_valid():
            old_product_type = ProductType.objects.get(pk=self.kwargs['pk'])
            new_product_type = form.instance

            # Only update stuff if vat rate or Moneybird ID has changed
            if (old_product_type.vat_rate == new_product_type.vat_rate) and (old_product_type.ledger_account_id == new_product_type.ledger_account_id):
                form.save()
                return redirect(self.success_url)

            moneybird, do_redirect = Moneybird.instantiate_or_redirect(request)
            if do_redirect: return do_redirect

            products = Product.objects.filter(product_type=old_product_type)
            sync_failed = False

            # First check if Ledger Account ID is valid
            try:
                moneybird.get_ledger_account(new_product_type.ledger_account_id)
            except MoneybirdNotFoundException:
                messages.error(request, "Moneybird Ledger Account ID does not exist.")
                return redirect(self.success_url)

            # For every product in the type, update the product in Moneybird with new VAT Rate and Ledger ID.
            for product in products:
                if product.moneybird_id:
                    product.product_type = new_product_type
                    try:
                        moneybird.update_product(product.moneybird_id, product.as_moneybird_dict())
                        messages.success(request, "Product {} updated successfully in Moneybird.".format(product.alexia_name))

                    except MoneybirdNotFoundException:
                        messages.error(request, "Moneybird Product does not exist for product {}, removing Moneybird ID and skipping.".format(product.alexia_name))
                        product.moneybird_id = ""
                        product.save()
                    except MoneybirdAPIException as e:
                        if isinstance(e, MoneybirdRateLimitExceededException):
                            messages.error(request, "Rate limit exceeded, try again after {} seconds.".format(e.response.headers['RateLimit-Remaining']))
                        else:
                            messages.error(request, "Failed to update product {} in Moneybird: {}: {}".format(product.alexia_name, e, e.response.text))
                        sync_failed = True

                else:
                    messages.warning(request, "Moneybird Product does not exist for product {}, skipping.".format(product.alexia_name))

            # Only save when Moneybird has succesfully updated the product
            if not sync_failed:
                form.save()

            return redirect(self.success_url)

        else:
            return render(request, self.template_name, {'form': form})


class ProductTypeDelete(LoginRequiredMixin, DeleteView):
    model = ProductType
    success_url = reverse_lazy('moneybird:product_types')

    def post(self, request, *args, **kwargs):
        try:
            return super(ProductTypeDelete, self).post(request, *args, **kwargs)
        except ProtectedError:
            messages.error(request, "Cannot delete this product type because it is still used by one or more products.")
            return redirect('moneybird:product_types')
