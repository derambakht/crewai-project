import { matchesAny } from "../util/common.js";
export const FULL_ACCESS = (id) => ({
    id,
    name: id,
    allowedServices: ["*"],
    deniedTools: [],
    readOnly: false,
});
export function principalFromConsumer(c) {
    return {
        id: c.id,
        name: c.name,
        allowedServices: c.allowedServices,
        deniedTools: c.deniedTools,
        readOnly: c.readOnly,
        toolMode: c.toolMode,
        rateLimitPerMinute: c.rateLimitPerMinute,
    };
}
export function canSeeService(p, service) {
    return matchesAny(p.allowedServices, service);
}
export function canUseTool(p, service, qualifiedName, tool) {
    if (!canSeeService(p, service))
        return false;
    if (matchesAny(p.deniedTools, qualifiedName))
        return false;
    if (p.readOnly && tool.annotations?.readOnlyHint !== true)
        return false;
    return true;
}
//# sourceMappingURL=policy.js.map