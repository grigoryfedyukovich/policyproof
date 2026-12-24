permit(principal is User, action == Action::"read", resource is Document)
when { principal.member };

permit(principal is User, action == Action::"edit", resource is Document)
when { resource.owner == principal };

forbid(principal is User, action, resource is Document)
when { principal.suspended };

forbid(principal is User, action, resource is Document)
when { resource.restricted && !context.approved };
