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
from apps.util.profiling import profile
from .models import Settings, Customer, Product, ProductType, ConceptOrder, ConceptOrderDrink, ConceptOrderDrinkLine


class Index(LoginRequiredMixin, ListView):
    queryset = ConceptOrder.objects.all().prefetch_related('conceptorderdrink_set')

    def get_context_data(self, **kwargs):
        context = super(Index, self).get_context_data(**kwargs)

        context['create_order_form'] = FileForm()
        context['create_order'] = OrderForm()

        # Getting the new products and product types that still need to be mapped.
        context['new_products'] = Product.objects.filter(Q(product_type__isnull=True))
        context['new_product_types'] = ProductType.objects.filter(Q(ledger_account_id__isnull=True) | Q(ledger_account_id__exact=""))
        
        # All customers are needed, because all customers are editable in the index page
        context['customer_list'] = Customer.objects.all()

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

            # If the product does not exist, we add it to the DB and MB
            if product_obj is None:
                product_obj = Product()
                product_obj.alexia_id = product_id
                product_obj.alexia_name = product_name
                product_obj.save()

                # moneybird, do_redirect = Moneybird.instantiate_or_redirect(request)
                # if do_redirect: return do_redirect
                
                # try:
                #     # Create the missing product in Moneybird
                #     moneybird.create_missing_product(request, product_obj, 0)
                #     messages.success(request, "Product updated successfully in Moneybird.")
    
                # except MoneybirdRateLimitExceededException as e:
                #     messages.error(request, "Rate limit exceeded, try again after {} seconds.".format(e.response.headers['RateLimit-Remaining']))
    
                # except MoneybirdAPIException as e:
                #     messages.error(request, "Failed to create product in Moneybird: {}: {}".format(e, e.response.text))

            # If the product already exists, we only update the name
            else:
                if product_obj.alexia_name != product_name:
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


class OrdersCreate(LoginRequiredMixin, FormView):
    # Option to create an order manually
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

        except MoneybirdRateLimitExceededException as e:
            messages.error(request, "Rate limit exceeded, try again after {} seconds.".format(e.response.headers['RateLimit-Remaining']))

        except MoneybirdAPIException as e:
            messages.error(request, "Failed to create missing customers or products in Moneybird: {}: {}".format(e, e.response.text))

        else:
            for order in orders:
                if order.conceptorderdrink_set.count() == 0:
                    messages.warning(request, "Order for {} has no drinks and will be skipped.".format(order.customer.alexia_name))
                    continue

                try:
                    moneybird_order = order.as_moneybird()
                    moneybird.create_invoice(moneybird_order)
                
                except MoneybirdAccountLimitReachedException:
                    messages.error(request, "Failed to create invoice for {}. Invoice limit reached.".format(order.customer.alexia_name))
                    break

                except MoneybirdRateLimitExceededException as e:
                    messages.error(request, "Rate limit exceeded, try again after {} seconds.".format(e.response.headers['RateLimit-Remaining']))
                    break

                except MoneybirdAPIException as e:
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

    def post(self, request, *args, **kwargs):
        form = self.form_class(request.POST, instance=self.model.objects.get(pk=self.kwargs['pk']))

        if form.is_valid():
            old_name  = Product.objects.get(pk=self.kwargs['pk']).alexia_name
            old_type = Product.objects.get(pk=self.kwargs['pk']).product_type
            old_mb_id = Product.objects.get(pk=self.kwargs['pk']).moneybird_id
            form.save()
            new_name = form.instance.alexia_name
            new_type = form.instance.product_type
            new_mb_id = form.instance.moneybird_id

            # Only update Moneybird if product name, type, or moneybird_id has changed
            if (old_name == new_name) and (old_type == new_type) and (old_mb_id == new_mb_id):
                return redirect(self.success_url)
            
            # Don't update Moneybird product if it doens't exist
            if not form.instance.moneybird_id:
                return redirect(self.success_url)

            moneybird, do_redirect = Moneybird.instantiate_or_redirect(request)
            if do_redirect: return do_redirect
            
            try:
                # Try to update the product in Moneybird, if it doesn't exist the moneybird_id is removed
                moneybird.update_product(form.instance.moneybird_id, form.instance.as_moneybird_update_dict())
                messages.success(request, "Product updated successfully in Moneybird.")

            except MoneybirdNotFoundException:
                messages.error(request, "Moneybird Product does not exist. Removing Moneybird ID for product {}.".format(form.instance.alexia_name))
                form.instance.moneybird_id = ""
                form.instance.save()
 
            except MoneybirdRateLimitExceededException as e:
                messages.error(request, "Rate limit exceeded, try again after {} seconds.".format(e.response.headers['RateLimit-Remaining']))

            except MoneybirdAPIException as e:
                messages.error(request, "Failed to update product in Moneybird: {}: {}".format(e, e.response.text))

            return redirect(self.success_url)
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


class ProductTypeDelete(LoginRequiredMixin, DeleteView):
    model = ProductType
    success_url = reverse_lazy('moneybird:product_types')

    def post(self, request, *args, **kwargs):
        try:
            return super(ProductTypeDelete, self).post(request, *args, **kwargs)
        except ProtectedError:
            messages.error(request, "Cannot delete this product type because it is still used by one or more products.")
            return redirect('moneybird:product_types')
