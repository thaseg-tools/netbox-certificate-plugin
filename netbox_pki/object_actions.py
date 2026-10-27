"""
Extra buttons on the Certificate and Certificate Authority detail pages, next to NetBox's own
Clone / Edit / Delete. Each one POSTs to a view in views.py that acts immediately (no form):

- Renew & Replace                   -> status becomes Automatic - Renew
- Create New with new Private Key   -> copy without certificate, private key and CSR
- Create New with same Private Key  -> copy without certificate

Both "Create New" copies get status Automatic - Requested (see RenewalMixin in models.py).
"""

from django.template import loader
from netbox.object_actions import ObjectAction


class PostObjectAction(ObjectAction):
    """An action rendered as a POST button (a state change), resolved to the URL named
    plugins:netbox_pki:<model>_<name> with the object's pk."""

    url_kwargs = ['pk']
    template_name = 'netbox_pki/buttons/post_action.html'
    icon = ''
    color = 'secondary'

    @classmethod
    def render(cls, context, obj, **kwargs):
        ctx = {
            'url': cls.get_url(obj),
            'label': cls.label,
            'icon': cls.icon,
            'color': cls.color,
            **kwargs,
        }
        # Passing the request makes {% csrf_token %} work in the button's form.
        return loader.render_to_string(cls.template_name, ctx, request=context['request'])


class RenewObject(PostObjectAction):
    name = 'renew'
    label = 'Renew & Replace'
    permissions_required = {'change'}
    icon = 'mdi-autorenew'
    color = 'purple'


class CreateNewWithNewKey(PostObjectAction):
    name = 'create_new_key'
    label = 'Create New with new Private Key'
    permissions_required = {'add'}
    icon = 'mdi-key-plus'
    color = 'teal'


class CreateNewWithSameKey(PostObjectAction):
    name = 'create_same_key'
    label = 'Create New with same Private Key'
    permissions_required = {'add'}
    icon = 'mdi-key-chain'
    color = 'cyan'


RENEWAL_ACTIONS = (RenewObject, CreateNewWithNewKey, CreateNewWithSameKey)
