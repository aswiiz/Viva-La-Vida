from .guests import is_guest


def guest(request):
    return {"is_guest": is_guest(request.user)}
