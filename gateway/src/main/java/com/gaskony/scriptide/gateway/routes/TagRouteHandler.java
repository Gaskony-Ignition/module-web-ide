package com.gaskony.scriptide.gateway.routes;

import com.gaskony.scriptide.gateway.exec.ExecAudit;
import com.gaskony.scriptide.gateway.exec.ExecPolicy;
import com.gaskony.scriptide.gateway.security.SessionSecurity;
import com.google.gson.Gson;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;
import com.google.gson.JsonParser;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.TypeUtilities;
import com.inductiveautomation.ignition.common.alarming.config.WellKnownAlarmPropertyDirectory;
import com.inductiveautomation.ignition.common.browsing.BrowseFilter;
import com.inductiveautomation.ignition.common.browsing.Results;
import com.inductiveautomation.ignition.common.config.ConfigurationPropertyModel;
import com.inductiveautomation.ignition.common.config.DescriptiveProperty;
import com.inductiveautomation.ignition.common.config.Property;
import com.inductiveautomation.ignition.common.model.values.BasicQualifiedValue;
import com.inductiveautomation.ignition.common.model.values.QualifiedValue;
import com.inductiveautomation.ignition.common.model.values.QualityCode;
import com.inductiveautomation.ignition.common.sqltags.model.types.DataTypeClass;
import com.inductiveautomation.ignition.common.tags.TagUtilities;
import com.inductiveautomation.ignition.common.tags.browsing.NodeDescription;
import com.inductiveautomation.ignition.common.tags.config.CollisionPolicy;
import com.inductiveautomation.ignition.common.tags.config.TagConfiguration;
import com.inductiveautomation.ignition.common.tags.config.TagConfigurationModel;
import com.inductiveautomation.ignition.common.tags.config.TagPropertyDirectory;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;
import com.inductiveautomation.ignition.common.tags.paths.parser.TagPathParser;
import com.inductiveautomation.ignition.gateway.dataroutes.RequestContext;
import com.inductiveautomation.ignition.gateway.model.GatewayContext;
import com.inductiveautomation.ignition.gateway.tags.model.GatewayTagManager;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.io.IOException;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.locks.ReentrantLock;
import java.util.function.BooleanSupplier;
import java.util.function.Function;
import java.util.function.Supplier;
import java.util.stream.Stream;
import java.util.stream.StreamSupport;

/**
 * The Tag Browser: browse, read, write, export, create and delete tags from the
 * browser.
 *
 * <h2>Administrator on every route, and the system security context</h2>
 *
 * <p>The completion-side {@code SdkTagBrowser} may answer to any authenticated
 * user because it returns NAMES only. A value, a write and a configuration are
 * not names, so every route here takes the same Administrator gate as the Query
 * Browser. Behind that gate the gateway's own {@link SecurityContext#systemContext()}
 * is used: an Administrator can already do anything the JVM can, so mapping them
 * onto per-tag security levels would restrict nothing a console run could not
 * undo, and would make the browser answer differently from the console.</p>
 *
 * <p>Writes, creates and deletes also re-check {@link ExecPolicy#executionEnabled()}
 * per request and are audited before they run, exactly as the Query Browser does
 * for SQL.</p>
 */
public final class TagRouteHandler {

    private static final Logger logger = LoggerFactory.getLogger(TagRouteHandler.class);

    static final long TIMEOUT_SECONDS = 10;

    /** Bound on how many children one browse returns. */
    static final int MAX_CHILDREN = 2000;

    /** Bound on how many paths one read may ask for. */
    static final int MAX_READ_PATHS = 500;

    /** As the platform's own export: an explicit null is an override, and leaving it out would undo it. */
    private static final Gson WHOLE_PRETTY = HandlerSupport.PRETTY_GSON.newBuilder().serializeNulls().create();

    /** One create or import into a provider at a time: each looks at the names that are there before it writes. */
    private static final Map<String, ReentrantLock> WRITING = new ConcurrentHashMap<>();

    private final GatewayContext context;
    private final Supplier<ExecAudit> audits;

    public TagRouteHandler(GatewayContext context, Supplier<ExecAudit> audits) {
        this.context = context;
        this.audits = audits;
    }

    // ==================== GET /api/tags/providers ====================

    public Object providers(RequestContext req, HttpServletResponse resp) {
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        JsonArray out = new JsonArray();
        for (TagProvider provider : manager.getTagProviders()) {
            out.add(provider.getName());
        }
        JsonObject body = new JsonObject();
        body.add("providers", out);
        return body;
    }

    // ==================== GET /api/tags/browse?path=[provider]a/b ====================

    /** One level of the tree, with each child's type, data type and (cheap) value. */
    public Object browse(RequestContext req, HttpServletResponse resp) {
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        TagPath path = parse(req.getParameter("path"));
        if (path == null) {
            return badPath(resp);
        }
        if (manager.getTagProvider(path.getSource()) == null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_NOT_FOUND,
                "No tag provider '" + path.getSource() + "'");
        }
        try {
            Results<NodeDescription> results = manager
                .browseAsync(path, BrowseFilter.NONE, SecurityContext.systemContext())
                .get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            Collection<NodeDescription> nodes = results == null ? null : results.getResults();
            JsonArray out = new JsonArray();
            boolean truncated = false;
            if (nodes != null) {
                for (NodeDescription node : nodes) {
                    if (out.size() >= MAX_CHILDREN) {
                        truncated = true;
                        break;
                    }
                    JsonObject row = new JsonObject();
                    row.addProperty("name", node.getName());
                    row.addProperty("hasChildren", node.hasChildren());
                    row.addProperty("objectType", String.valueOf(node.getObjectType()));
                    row.addProperty("dataType", node.getDataType() == null ? null : node.getDataType().name());
                    if (node.getSubTypeId() != null && !node.getSubTypeId().isEmpty()) {
                        row.addProperty("typeId", node.getSubTypeId());
                    }
                    out.add(row);
                }
            }
            JsonObject body = new JsonObject();
            body.add("children", out);
            if (truncated) {
                body.addProperty("truncated", true);
            }
            return body;
        } catch (Exception e) {
            return failure(resp, "Could not browse '" + req.getParameter("path") + "'", e);
        }
    }

    // ==================== POST /api/tags/read  {paths: [...]} ====================

    /**
     * POST, not GET: a path list is long and a tag name may hold characters a
     * query string mangles.
     */
    public Object read(RequestContext req, HttpServletResponse resp) throws IOException {
        Object csrf = HandlerSupport.enforceCsrf(req, resp);
        if (csrf != null) {
            return csrf;
        }
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        PathsRequest body = readBody(req, PathsRequest.class);
        if (body == null || body.paths == null || body.paths.isEmpty()) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Request body must contain 'paths'");
        }
        if (body.paths.size() > MAX_READ_PATHS) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "At most " + MAX_READ_PATHS + " paths per read");
        }
        List<TagPath> paths = parseAll(body.paths);
        if (paths == null) {
            return badPath(resp);
        }
        try {
            List<QualifiedValue> values = manager.readAsync(paths, SecurityContext.systemContext())
                .get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            JsonArray out = new JsonArray();
            for (int i = 0; i < paths.size(); i++) {
                QualifiedValue value = values.get(i);
                JsonObject row = new JsonObject();
                row.addProperty("path", body.paths.get(i));
                row.add("value", jsonValue(value.getValue()));
                row.addProperty("quality", value.getQuality().toString());
                row.addProperty("good", value.getQuality().isGood());
                row.addProperty("timestamp", value.getTimestamp().toInstant().toString());
                out.add(row);
            }
            JsonObject result = new JsonObject();
            result.add("values", out);
            return result;
        } catch (Exception e) {
            return failure(resp, "Could not read tags", e);
        }
    }

    // ==================== POST /api/tags/write  {path, value} ====================

    public Object write(RequestContext req, HttpServletResponse resp) throws IOException {
        Object gate = mutationGate(req, resp);
        if (gate != null) {
            return gate;
        }
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        WriteRequest body = readBody(req, WriteRequest.class);
        if (body == null || body.path == null || body.value == null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Request body must contain 'path' and 'value'");
        }
        TagPath path = parse(body.path);
        if (path == null) {
            return badPath(resp);
        }
        // A write to one of its properties, such as `a.EngHigh`, is not of the tag's data type.
        if ((path.getProperty() == null || "value".equalsIgnoreCase(path.getProperty().getName()))
            && !body.value.isJsonNull()) {
            try {
                TagProvider provider = manager.getTagProvider(path.getSource());
                TagConfigurationModel local = provider == null ? null : fetch(provider, path, false, true);
                String localJson = local == null ? null : toJson(local);
                // With no tag there, the write itself answers so.
                if (localJson != null && !isUnknown(localJson)) {
                    JsonObject config = parseObject(localJson);
                    config.add("value", body.value);
                    String problem = rangeProblem(provider, path, config, true);
                    if (problem != null) {
                        return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST, problem);
                    }
                }
            } catch (Exception e) {
                // With no data type to judge a number by, it is not sent: the platform could wrap or cut it.
                if (holdsUnjudgedNumber(body.value)) {
                    return failure(resp, "Could not write '" + body.path + "'", e);
                }
                logger.debug("Writing '{}' without checking its range: {}", body.path, e.toString());
            }
        }
        String propertyProblem = writtenPropertyProblem(path, body.value);
        if (propertyProblem != null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST, propertyProblem);
        }
        audit(req, "tag-write:" + body.path, body.value.toString());
        try {
            // 8.3 answers a list of QualityCode; 2027 answers a list of WriteResult (a record that
            // carries the quality). The generic type is erased, so read the elements as Objects.
            List<?> raw = manager
                .writeAsync(List.of(path), List.of(new BasicQualifiedValue(plainValue(body.value))),
                    SecurityContext.systemContext())
                .get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            List<QualityCode> codes;
            try {
                codes = writeQualities(raw);
            } catch (IllegalStateException e) {
                return outcomeUnknown(resp, "The write to '" + body.path + "'", e.getMessage(), e);
            }
            return qualityResult(resp, codes);
        } catch (TimeoutException e) {
            return outcomeUnknown(resp, "The write to '" + body.path + "'",
                "no answer in " + TIMEOUT_SECONDS + " s", e);
        } catch (Exception e) {
            return failure(resp, "Could not write '" + body.path + "'", e);
        }
    }

    private static final String NO_PUSH_ANSWER = "no answer in " + HandlerSupport.PUSH_TIMEOUT_SECONDS + " s";

    /** For a change that was sent and may have landed, so "could not" would be untrue. */
    private static Object outcomeUnknown(HttpServletResponse resp, String change, String reason, Exception e) {
        String message = change + " was sent, but its outcome is unknown";
        logger.warn(message, e);
        JsonObject body = HandlerSupport.error(resp, HttpServletResponse.SC_BAD_GATEWAY, message + ": " + reason);
        body.addProperty("outcomeUnknown", true);
        return body;
    }

    /**
     * The qualities out of a write's result list. Ignition 8.3 returns {@code QualityCode}s;
     * Ignition 2027 returns {@code WriteResult} records whose {@code quality()} is the code. The
     * record is not in the 8.3 SDK this module compiles against, so it is read by name.
     */
    static List<QualityCode> writeQualities(List<?> raw) {
        List<QualityCode> out = new ArrayList<>(raw.size());
        for (Object item : raw) {
            if (item instanceof QualityCode code) {
                out.add(code);
                continue;
            }
            Exception cause = null;
            try {
                Object quality = item == null ? null : item.getClass().getMethod("quality").invoke(item);
                if (quality instanceof QualityCode code) {
                    out.add(code);
                    continue;
                }
            } catch (ReflectiveOperationException e) {
                cause = e;
            }
            throw new IllegalStateException("Unrecognised tag write result: "
                + (item == null ? "null" : item.getClass().getName()), cause);
        }
        return out;
    }

    // ==================== GET /api/tags/config?path=... ====================

    /** The tag's full configuration (children included) as JSON, as {@code system.tag.getConfiguration}. */
    public Object config(RequestContext req, HttpServletResponse resp) {
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        TagPath path = parse(req.getParameter("path"));
        if (path == null) {
            return badPath(resp);
        }
        try {
            TagProvider provider = manager.getTagProvider(path.getSource());
            if (provider == null) {
                return HandlerSupport.error(resp, HttpServletResponse.SC_NOT_FOUND,
                    "No tag provider '" + path.getSource() + "'");
            }
            List<TagConfigurationModel> models = tagConfigs(provider, List.of(path), true, false)
                .get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            if (models == null || models.isEmpty() || models.get(0) == null) {
                return HandlerSupport.error(resp, HttpServletResponse.SC_NOT_FOUND,
                    "No tag at '" + req.getParameter("path") + "'");
            }
            JsonObject body = new JsonObject();
            body.addProperty("json", TagJson.of(models.get(0)));
            return body;
        } catch (Exception e) {
            return failure(resp, "Could not read the configuration of '" + req.getParameter("path") + "'", e);
        }
    }

    // ==================== POST /api/tags/create  {basePath, json, collision} ====================

    /**
     * Create tags from a configuration JSON document under {@code basePath}, the
     * way {@code system.tag.configure} does. One shape covers an atomic tag, a
     * folder, a UDT definition and a UDT instance: the JSON's {@code tagType} says
     * which.
     */
    public Object create(RequestContext req, HttpServletResponse resp) throws IOException {
        Object gate = mutationGate(req, resp);
        if (gate != null) {
            return gate;
        }
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        CreateRequest body = readBody(req, CreateRequest.class);
        if (body == null || body.basePath == null || body.json == null || body.json.isBlank()) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Request body must contain 'basePath' and 'json'");
        }
        TagPath base = parse(body.basePath);
        if (base == null) {
            return badPath(resp);
        }
        CollisionPolicy policy = collisionPolicy(body.collision);
        String problem = NewTags.rangeProblem(manager.getTagProvider(base.getSource()), base, body.json, policy);
        if (problem != null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST, problem);
        }
        JsonObject document = parseObject(body.json);
        if (policy == CollisionPolicy.Rename && document != null && NewTags.bringsTypes(base, document)) {
            // The platform's save then replaces definitions that are there.
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "A create cannot give the UDT definitions in '_types_' new names; import the document instead");
        }
        audit(req, "tag-create:" + body.basePath, body.json);
        ReentrantLock turn = turnIn(base);
        if (turn == null) {
            return notItsTurn(resp, "create");
        }
        try {
            // The raw JSON text: toTagConfiguration parses a String with the tag
            // Gson itself, and rejects both a JsonElement and a plain Map as an
            // "unknown type".
            TagProvider provider = manager.getTagProvider(base.getSource());
            if (provider == null) {
                return HandlerSupport.error(resp, HttpServletResponse.SC_NOT_FOUND,
                    "No tag provider '" + base.getSource() + "'");
            }
            String json = policy == CollisionPolicy.Rename && document != null && new KeepBoth(provider, base).rename(document)
                ? HandlerSupport.WHOLE_GSON.toJson(document) : body.json;
            NewTags sent = NewTags.of(provider, base, document, policy);
            // The write timeout, not the read one: a pasted config can hold
            // thousands of tags.
            List<QualityCode> codes = provider.saveTagConfigsAsync(TagUtilities.toTagConfiguration(exact(json), base), policy)
                .get(HandlerSupport.PUSH_TIMEOUT_SECONDS, TimeUnit.SECONDS);
            long written = System.currentTimeMillis();
            JsonObject result = (JsonObject) qualityResult(resp, codes);
            sent.checkKept(result, codes, written);
            return result;
        } catch (TimeoutException e) {
            return outcomeUnknown(resp, "The create under '" + body.basePath + "'", NO_PUSH_ANSWER, e);
        } catch (Exception e) {
            return failure(resp, "Could not create tags under '" + body.basePath + "'", e);
        } finally {
            turn.unlock();
        }
    }

    /** The turn of a create or an import into this provider, held; {@code null} when the one before takes too long. */
    private static ReentrantLock turnIn(TagPath base) {
        ReentrantLock turn = WRITING.computeIfAbsent(String.valueOf(base.getSource()).toLowerCase(Locale.ROOT),
            each -> new ReentrantLock(true));
        try {
            return turn.tryLock(HandlerSupport.PUSH_TIMEOUT_SECONDS, TimeUnit.SECONDS) ? turn : null;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return null;
        }
    }

    private static Object notItsTurn(HttpServletResponse resp, String what) {
        return HandlerSupport.error(resp, HttpServletResponse.SC_SERVICE_UNAVAILABLE,
            "Another create or import into this tag provider is still running. This " + what + " was not sent; try again");
    }

    // ==================== POST /api/tags/delete  {paths} ====================

    public Object delete(RequestContext req, HttpServletResponse resp) throws IOException {
        Object gate = mutationGate(req, resp);
        if (gate != null) {
            return gate;
        }
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        PathsRequest body = readBody(req, PathsRequest.class);
        if (body == null || body.paths == null || body.paths.isEmpty()) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Request body must contain 'paths'");
        }
        List<TagPath> paths = parseAll(body.paths);
        if (paths == null) {
            return badPath(resp);
        }
        audit(req, "tag-delete", String.join("\n", body.paths));
        int removed = 0;
        List<String> deleted = new ArrayList<>();
        try {
            // One call per path (removal is provider-level), with a MUTABLE list:
            // the platform sorts it in place and List.of() throws inside its executor.
            List<QualityCode> codes = new ArrayList<>();
            for (TagPath path : paths) {
                TagProvider provider = manager.getTagProvider(path.getSource());
                if (provider == null) {
                    return HandlerSupport.error(resp, HttpServletResponse.SC_NOT_FOUND,
                        "No tag provider '" + path.getSource() + "'");
                }
                List<QualityCode> answer = provider
                    .removeTagConfigsAsync(new ArrayList<>(List.of(path)), SecurityContext.systemContext())
                    .get(HandlerSupport.PUSH_TIMEOUT_SECONDS, TimeUnit.SECONDS);
                codes.addAll(answer);
                if (answer.stream().allMatch(QualityCode::isGood)) {
                    deleted.add(body.paths.get(removed));
                }
                removed++;
            }
            return qualityResult(resp, codes);
        } catch (TimeoutException e) {
            String later = removed + 1 < paths.size() ? "; the paths after it were not sent" : "";
            return outcomeUnknown(resp, "The delete of '" + body.paths.get(removed) + "'",
                NO_PUSH_ANSWER + alreadyDeleted(deleted) + later, e);
        } catch (Exception e) {
            return failure(resp, "Could not delete tags" + alreadyDeleted(deleted), e);
        }
    }

    /** What a delete that stopped part-way had already removed, so nobody has to guess. */
    private static String alreadyDeleted(List<String> paths) {
        return paths.isEmpty() ? "" : "; already deleted: '" + String.join("', '", paths) + "'";
    }


    // ==================== GET /api/tags/edit?path=... ====================

    /**
     * One tag's own configuration for the editor, children excluded (they are
     * edited individually).
     *
     * <p>Measured on 8.3.8: with {@code localPropsOnly} an atomic tag returns every
     * property it sets itself (inherited UDT-member values are absent), a UDT
     * instance returns only its typeId, parameters and own overrides, and a UDT
     * definition returns its parameters; {@code resolved} (localPropsOnly=false)
     * is identical to it, so the effective configuration is built here: the
     * model's inherited configuration (only filled when localPropsOnly is false;
     * a UDT instance or member carries its type's values, anything else has none)
     * serialised like a config, with the local overrides merged over it. The
     * signature hashes {@code local}, which is what {@link #save} compares.</p>
     */
    public Object edit(RequestContext req, HttpServletResponse resp) {
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        TagPath path = parse(req.getParameter("path"));
        if (path == null) {
            return badPath(resp);
        }
        TagProvider provider = manager.getTagProvider(path.getSource());
        if (provider == null) {
            return noProvider(resp, path);
        }
        try {
            TagConfigurationModel local = fetch(provider, path, false, true);
            String localJson = local == null ? null : toJson(local);
            if (localJson == null || isUnknown(localJson)) {
                return noTag(resp, req.getParameter("path"));
            }
            JsonObject inherited = inheritedJson(path, fetch(provider, path, false, false));
            JsonObject resolved = merge(inherited, parseObject(localJson));
            JsonObject body = new JsonObject();
            body.addProperty("local", localJson);
            body.addProperty("resolved", WHOLE_PRETTY.toJson(resolved));
            body.add("inherited", inherited);
            body.addProperty("signature", signature(localJson));
            body.addProperty("tagType", tagTypeOf(localJson));
            body.addProperty("isInherited", local.isInherited());
            body.addProperty("udtMember", local.isUdtMember());
            return body;
        } catch (Exception e) {
            return failure(resp, "Could not read '" + req.getParameter("path") + "' for editing", e);
        }
    }

    // ==================== POST /api/tags/save  {path, json, signature} ====================

    /**
     * Replace one tag's own configuration. Overwrite is what makes a property
     * absent from the JSON revert to its default or inherited value (MergeOverwrite
     * keeps the old one). But Overwrite also drops the children of a UDT definition
     * or instance (a folder merges), so the existing children are re-attached to
     * the document before saving.
     */
    public Object save(RequestContext req, HttpServletResponse resp) throws IOException {
        Object gate = mutationGate(req, resp);
        if (gate != null) {
            return gate;
        }
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        SaveRequest body = readBody(req, SaveRequest.class);
        if (body == null || body.path == null || body.json == null || body.signature == null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Request body must contain 'path', 'json' and 'signature'");
        }
        TagPath path = parse(body.path);
        if (path == null) {
            return badPath(resp);
        }
        TagProvider provider = manager.getTagProvider(path.getSource());
        if (provider == null) {
            return noProvider(resp, path);
        }
        JsonObject edited = named(parseObject(body.json));
        if (edited == null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "'json' must be one JSON object, the tag's configuration");
        }
        boolean sent = false;
        try {
            TagConfigurationModel local = fetch(provider, path, false, true);
            String currentJson = local == null ? null : toJson(local);
            if (currentJson == null || isUnknown(currentJson)) {
                return noTag(resp, body.path);
            }
            String currentSignature = signature(currentJson);
            if (!currentSignature.equals(body.signature)) {
                JsonObject conflict = HandlerSupport.error(resp, HttpServletResponse.SC_CONFLICT,
                    "'" + body.path + "' changed on the gateway since it was opened");
                conflict.addProperty("signature", currentSignature);
                return conflict;
            }
            if ("DataSet".equals(NewTags.text(edited.get("dataType"))) && "".equals(NewTags.text(edited.get("value")))) {
                // The form's empty field. The platform's copy of the value beside it would become the value again.
                edited.add("value", JsonNull.INSTANCE);
                edited.remove("defaultValue");
            }
            String problem = identityProblem(edited, path.getItemName(), tagTypeOf(currentJson));
            if (problem == null) {
                problem = rangeProblem(provider, path, edited, false);
            }
            JsonObject before = parseObject(currentJson);
            JsonElement beside = problem == null ? Inherited.beside(provider, path, edited) : null;
            problem = problem == null ? Inherited.problem(beside, before, edited) : problem;
            if (problem != null) {
                return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST, problem);
            }
            edited.addProperty("name", path.getItemName());
            JsonObject existing = parseObject(toJson(fetch(provider, path, true, true)));
            if (existing != null && existing.has("tags")) {
                edited.add("tags", existing.get("tags"));
            } else {
                edited.remove("tags");
            }
            audit(req, "tag-save:" + body.path, body.json);
            List<TagConfiguration> configs;
            try {
                configs = TagUtilities.toTagConfiguration(HandlerSupport.WHOLE_GSON.toJson(ExactNumbers.asText(edited)),
                    path.getParentPath());
            } catch (Exception e) {
                return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                    "Not a valid tag configuration: " + rootMessage(e));
            }
            boolean isType = path.toStringPartial().toLowerCase(Locale.ROOT).startsWith(NewTags.TYPES + "/");
            Set<String> retyped = existing == null ? Set.of() : OwnValues.retyped(existing, edited);
            boolean changes = retyped == null || !retyped.isEmpty();
            JsonObject root = changes && isType ? OwnValues.allBefore(provider, path.getSource()) : null;
            Map<String, JsonElement> owned = !changes ? Map.of() : OwnValues.beforeSave(path, isType, root, existing, edited);
            Inherited inherited = Inherited.beforeSave(provider, path, root, existing, edited, beside, retyped);
            sent = true;
            List<QualityCode> codes = provider
                .saveTagConfigsAsync(configs, CollisionPolicy.Overwrite, SecurityContext.systemContext())
                .get(HandlerSupport.PUSH_TIMEOUT_SECONDS, TimeUnit.SECONDS);
            long answered = System.currentTimeMillis();
            JsonObject result = (JsonObject) qualityResult(resp, codes);
            // The write has answered: whatever happens to this read, the save happened.
            try {
                List<String> stayed = NewTags.stayedAfterSave(provider, path, before, edited, answered);
                TagConfigurationModel after = fetch(provider, path, false, true);
                // Another user's save can land before this read. Their signature handed back as ours would let
                // the next save overwrite them; with none, that save is refused and the page merges.
                String now = after == null ? null : toJson(after);
                JsonObject written = asStored(edited, path.getParentPath());
                JsonObject stored = now == null ? null : asStored(parseObject(now), path.getParentPath());
                if (written != null && stored != null && !written.has("value") && stored.has("value") && (stored.get("value").isJsonNull()
                    || beside != null && OwnValues.isSame(beside, stored.get("value")))) {
                    // The platform's own, for a tag that gets another data type: none, or for a member its definition's.
                    stored.remove("value");
                }
                if (written != null && stored != null && !written.has("defaultValue")) {
                    // And this, for one that becomes a memory tag: the value once more.
                    stored.remove("defaultValue");
                }
                if (written != null && stored != null && HandlerSupport.sameJson(written, stored)) {
                    result.addProperty("signature", signature(now));
                }
                List<String> lost = new ArrayList<>(savedValuesNotKept(provider, path, edited, now));
                lost.addAll(lost.isEmpty() ? stayed : List.of());
                if (changes && owned == null) {
                    lost.add(OwnValues.NOT_COMPARED);
                } else if (changes) {
                    lost.addAll(OwnValues.changed(provider, owned, retyped, answered));
                }
                lost.addAll(inherited.lost(answered));
                sayNotKept(result, lost);
            } catch (Exception e) {
                logger.warn("Saved '{}', but reading it back failed", body.path, e);
                result.addProperty("warning", "Reading it back afterwards "
                    + (e instanceof TimeoutException ? "timed out" : "failed: " + rootMessage(e))
                    + ": reopen the tag before editing it again.");
            }
            return result;
        } catch (TimeoutException e) {
            // The reads before the write time out too, and then nothing was sent.
            return sent ? outcomeUnknown(resp, "The save of '" + body.path + "'", "the gateway did not answer in time", e)
                : failure(resp, "Could not save '" + body.path + "'", e);
        } catch (Exception e) {
            return failure(resp, "Could not save '" + body.path + "'", e);
        }
    }

    // ==================== POST /api/tags/model  {path, json} ====================

    /**
     * The properties that apply to a configuration, so the form shows only what
     * the platform would. Measured: the history sub-properties appear only with
     * historyEnabled=true (sampleMode swaps the minimum-time pair for
     * historySampleRate* or historyTagGroup), a valueSource swaps its own set,
     * scaleMode other than Off adds rawLow..clampMode, deadbandMode Off drops
     * deadband, and alarms are a single {@code alarms} property whose members
     * are not described here. The generic model serves every tag type.
     */
    public Object model(RequestContext req, HttpServletResponse resp) throws IOException {
        Object csrf = HandlerSupport.enforceCsrf(req, resp);
        if (csrf != null) {
            return csrf;
        }
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        ModelRequest body = readBody(req, ModelRequest.class);
        if (body == null || body.path == null || body.json == null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Request body must contain 'path' and 'json'");
        }
        TagPath path = parse(body.path);
        if (path == null) {
            return badPath(resp);
        }
        TagProvider provider = manager.getTagProvider(path.getSource());
        if (provider == null) {
            return noProvider(resp, path);
        }
        List<TagConfiguration> configs;
        try {
            configs = TagUtilities.toTagConfiguration(body.json, parse("[" + path.getSource() + "]"));
        } catch (Exception e) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Not a valid tag configuration: " + rootMessage(e));
        }
        if (configs == null || configs.isEmpty()) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "'json' holds no tag configuration");
        }
        try {
            ConfigurationPropertyModel model = provider.getTagConfigModelAsync()
                .get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            JsonArray out = new JsonArray();
            for (Property<?> property : model.getApplicableProperties(configs.get(0), false)) {
                out.add(describe(model, property));
            }
            JsonObject result = new JsonObject();
            result.add("properties", out);
            return result;
        } catch (Exception e) {
            return failure(resp, "Could not read the property model", e);
        }
    }

    // ==================== POST /api/tags/rename  {path, newName} ====================

    public Object rename(RequestContext req, HttpServletResponse resp) throws IOException {
        Object gate = mutationGate(req, resp);
        if (gate != null) {
            return gate;
        }
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        RenameRequest body = readBody(req, RenameRequest.class);
        if (body == null || body.path == null || body.newName == null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Request body must contain 'path' and 'newName'");
        }
        TagPath path = parse(body.path);
        if (path == null) {
            return badPath(resp);
        }
        if (!validName(body.newName)) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "A tag name cannot be blank or contain / [ ] or leading/trailing spaces");
        }
        if (manager.getTagProvider(path.getSource()) == null) {
            return noProvider(resp, path);
        }
        // Checked here because the platform's own refusal reads "The path ...
        // cannot accept tags", which says nothing about the name being taken.
        if (siblingExists(manager, path, body.newName)) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_CONFLICT,
                "A tag named '" + body.newName + "' already exists there");
        }
        audit(req, "tag-rename:" + body.path, body.newName);
        try {
            List<QualityCode> codes = manager
                .renameTag(path, body.newName, CollisionPolicy.Abort, SecurityContext.systemContext())
                .get(HandlerSupport.PUSH_TIMEOUT_SECONDS, TimeUnit.SECONDS);
            return qualityResult(resp, codes);
        } catch (TimeoutException e) {
            return outcomeUnknown(resp, "The rename of '" + body.path + "'", NO_PUSH_ANSWER, e);
        } catch (Exception e) {
            return failure(resp, "Could not rename '" + body.path + "'", e);
        }
    }

    /** Tag names are case-insensitive in Ignition, so "Pump" collides with "pump". */
    private static boolean siblingExists(GatewayTagManager manager, TagPath path, String newName) {
        TagPath parent = path.getParentPath();
        if (parent == null || newName.equalsIgnoreCase(path.getItemName())) {
            return false;
        }
        try {
            Results<NodeDescription> results = manager
                .browseAsync(parent, BrowseFilter.NONE, SecurityContext.systemContext())
                .get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            if (results == null || results.getResults() == null) {
                return false;
            }
            for (NodeDescription node : results.getResults()) {
                if (newName.equalsIgnoreCase(node.getName())) {
                    return true;
                }
            }
        } catch (Exception e) {
            // Unknown is not "taken": let the platform's own check decide.
            logger.debug("Sibling check failed for '{}': {}", path, e.toString());
        }
        return false;
    }

    // ==================== POST /api/tags/move  {paths, destination, copy, collision} ====================

    /**
     * Move or copy tags. A copy into the folder the tag already sits in defaults
     * to Rename (so duplicate works); the platform picks the next free name by
     * counting up the trailing number, T1 -> T2 -> T3.
     */
    public Object move(RequestContext req, HttpServletResponse resp) throws IOException {
        Object gate = mutationGate(req, resp);
        if (gate != null) {
            return gate;
        }
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        MoveRequest body = readBody(req, MoveRequest.class);
        if (body == null || body.paths == null || body.paths.isEmpty() || body.destination == null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Request body must contain 'paths' and 'destination'");
        }
        if (body.paths.size() > MAX_READ_PATHS) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "At most " + MAX_READ_PATHS + " paths per move");
        }
        List<TagPath> paths = parseAll(body.paths);
        TagPath destination = parse(body.destination);
        if (paths == null || destination == null) {
            return badPath(resp);
        }
        for (TagPath path : paths) {
            if (!path.getSource().equals(destination.getSource())) {
                return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                    "Every path and the destination must be in the same tag provider");
            }
        }
        if (manager.getTagProvider(destination.getSource()) == null) {
            return noProvider(resp, destination);
        }
        boolean copy = Boolean.TRUE.equals(body.copy);
        boolean sameParent = true;
        for (TagPath path : paths) {
            sameParent &= path.getParentPath().toStringFull().equals(destination.toStringFull());
        }
        CollisionPolicy policy = moveCollisionPolicy(body.collision, copy && sameParent);
        audit(req, (copy ? "tag-copy:" : "tag-move:") + body.destination,
            String.join("\n", body.paths) + "\n" + policy);
        try {
            List<QualityCode> codes = manager
                .moveTagsAsync(new ArrayList<>(paths), destination, copy, policy, SecurityContext.systemContext())
                .get(HandlerSupport.PUSH_TIMEOUT_SECONDS, TimeUnit.SECONDS);
            return qualityResult(resp, codes);
        } catch (TimeoutException e) {
            return outcomeUnknown(resp, "The " + (copy ? "copy" : "move") + " to '" + body.destination + "'",
                NO_PUSH_ANSWER, e);
        } catch (Exception e) {
            return failure(resp, "Could not " + (copy ? "copy" : "move") + " tags to '" + body.destination + "'", e);
        }
    }

    // ==================== POST /api/tags/import  {basePath, content, format, collision} ====================

    /**
     * Import an export. The platform's format strings are {@code json} (the
     * {@code system.tag.exportTags} shape, either one tag or {"tags":[..]}) and
     * {@code xml}. The 8.x Designer export (it carries {@code MinVersion}) imports
     * faithfully as it stands, nested under the base path. A pre-8 document is the
     * flat format whose {@code path} attributes count from the provider root and
     * which the platform imports there regardless of the base path, so those
     * attributes are rebased under it first ({@link TagXml}).
     */
    public Object importTags(RequestContext req, HttpServletResponse resp) throws IOException {
        Object gate = mutationGate(req, resp);
        if (gate != null) {
            return gate;
        }
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        ImportRequest body = readBody(req, ImportRequest.class);
        if (body == null || body.basePath == null || body.content == null || body.content.isBlank()) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Request body must contain 'basePath' and 'content'");
        }
        String format = body.format == null ? "json" : body.format.toLowerCase(Locale.ROOT);
        if (!IMPORT_FORMATS.contains(format)) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "'format' must be json or xml");
        }
        TagPath base = parse(body.basePath);
        if (base == null) {
            return badPath(resp);
        }
        TagProvider provider = manager.getTagProvider(base.getSource());
        if (provider == null) {
            return noProvider(resp, base);
        }
        // JSON only, as for the names below: an XML document's numbers are not checked.
        CollisionPolicy policy = collisionPolicy(body.collision);
        String problem = "json".equals(format) ? NewTags.rangeProblem(provider, base, body.content, policy) : null;
        if (problem != null) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST, problem);
        }
        audit(req, "tag-import:" + body.basePath, format + " " + body.content.length() + " chars");
        ReentrantLock turn = turnIn(base);
        if (turn == null) {
            return notItsTurn(resp, "import");
        }
        try {
            boolean xml = "xml".equals(format);
            boolean legacy = xml && !TagXml.isCurrentFormat(body.content);
            String content = body.content;
            JsonObject document = xml ? null : parseObject(content);
            CollisionPolicy sentPolicy = policy;
            if (policy == CollisionPolicy.Rename) {
                KeepBoth names = new KeepBoth(provider, base);
                if (xml) {
                    content = TagXml.renameTaken(content, base, names);
                    // Every taken name is a free one now, and the folders above the base path must not get one.
                    sentPolicy = legacy ? CollisionPolicy.Abort : policy;
                } else if (document != null) {
                    content = names.rename(document) ? HandlerSupport.WHOLE_GSON.toJson(document) : content;
                }
            }
            NewTags sentTags = NewTags.of(provider, base,
                xml ? TagXml.outline(content, policy == CollisionPolicy.Ignore) : document, sentPolicy)
                .namingThose(policy == CollisionPolicy.Abort).fromText(xml);
            List<JsonObject> folders = new ArrayList<>();
            if (xml) {
                content = TagXml.takeOutFolders(content, base, folders);
            } else if (document != null) {
                JsonObject rest = BareFolders.takeOut(base, document, folders);
                content = rest == document ? content : HandlerSupport.WHOLE_GSON.toJson(rest);
            }
            List<QualityCode> codes = new ArrayList<>(BareFolders.make(provider, base, folders, sentPolicy));
            String sent = legacy ? TagXml.rebaseLegacy(content, base.toStringPartial()) : xml ? content : exact(content);
            codes.addAll(provider.importTagsAsync(base, sent, format, sentPolicy, SecurityContext.systemContext())
                .get(HandlerSupport.PUSH_TIMEOUT_SECONDS, TimeUnit.SECONDS));
            long written = System.currentTimeMillis();
            JsonObject result = (JsonObject) qualityResult(resp, codes);
            sentTags.checkKept(result, codes, written);
            if (codes.isEmpty() && folders.isEmpty()) {
                sayNotKept(result, List.of("There is no tag in this file, so nothing was imported"));
            }
            return result;
        } catch (org.xml.sax.SAXException e) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST, "Not valid XML: " + rootMessage(e));
        } catch (TimeoutException e) {
            return outcomeUnknown(resp, "The import under '" + body.basePath + "'", NO_PUSH_ANSWER, e);
        } catch (Exception e) {
            return failure(resp, "Could not import tags under '" + body.basePath + "'", e);
        } finally {
            turn.unlock();
        }
    }

    // ==================== GET /api/tags/export?path=a&path=b ====================

    /**
     * The recursive configuration of one tag, or {"tags":[..]} for several, as
     * {@code system.tag.exportTags} writes ({@code json}); with {@code format=xml}
     * the Designer's XML export, produced by the platform's own exporter.
     */
    public Object export(RequestContext req, HttpServletResponse resp) {
        GatewayTagManager manager = manager();
        if (manager == null) {
            return unavailable(resp);
        }
        String format = req.getRequest().getParameter("format");
        format = format == null || format.isBlank() ? "json" : format.toLowerCase(Locale.ROOT);
        if (!IMPORT_FORMATS.contains(format)) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST, "'format' must be json or xml");
        }
        String[] raw = req.getRequest().getParameterValues("path");
        if (raw == null || raw.length == 0 || raw.length > MAX_READ_PATHS) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
                "Give between 1 and " + MAX_READ_PATHS + " 'path' parameters");
        }
        List<TagPath> paths = parseAll(List.of(raw));
        if (paths == null) {
            return badPath(resp);
        }
        if ("xml".equals(format)) {
            return exportXml(manager, paths, raw, resp);
        }
        try {
            JsonArray tags = new JsonArray();
            for (int i = 0; i < paths.size(); i++) {
                TagProvider provider = manager.getTagProvider(paths.get(i).getSource());
                if (provider == null) {
                    return noProvider(resp, paths.get(i));
                }
                TagConfigurationModel model = fetch(provider, paths.get(i), true, false);
                String json = model == null ? null : toJson(model);
                if (json == null || isUnknown(json)) {
                    return noTag(resp, raw[i]);
                }
                tags.add(JsonParser.parseString(json));
            }
            JsonObject body = new JsonObject();
            if (tags.size() == 1) {
                body.addProperty("json", WHOLE_PRETTY.toJson(tags.get(0)));
            } else {
                JsonObject wrapper = new JsonObject();
                wrapper.add("tags", tags);
                body.addProperty("json", WHOLE_PRETTY.toJson(wrapper));
            }
            return body;
        } catch (Exception e) {
            return failure(resp, "Could not export tags", e);
        }
    }

    private Object exportXml(GatewayTagManager manager, List<TagPath> paths, String[] raw,
                             HttpServletResponse resp) {
        try {
            for (int i = 0; i < paths.size(); i++) {
                TagProvider provider = manager.getTagProvider(paths.get(i).getSource());
                if (provider == null) {
                    return noProvider(resp, paths.get(i));
                }
                TagConfigurationModel model = fetch(provider, paths.get(i), false, true);
                String json = model == null ? null : toJson(model);
                if (json == null || isUnknown(json)) {
                    return noTag(resp, raw[i]);
                }
            }
            String xml = TagXmlExport.export(paths, manager::getTagProvider);
            JsonObject body = new JsonObject();
            body.addProperty("xml", xml);
            return body;
        } catch (TagXmlExport.Unavailable e) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_NOT_IMPLEMENTED,
                "This gateway cannot write the XML export; use JSON.");
        } catch (Exception e) {
            return failure(resp, "Could not export tags", e);
        }
    }

    // ==================== helpers ====================

    private GatewayTagManager manager() {
        return context == null ? null : context.getTagManager();
    }

    private static Object unavailable(HttpServletResponse resp) {
        return HandlerSupport.error(resp, HttpServletResponse.SC_SERVICE_UNAVAILABLE,
            "The tag manager is not available.");
    }

    /**
     * {@code TagProvider.getTagConfigsAsync}, for both platforms from one binary. 8.3 takes
     * {@code (List<TagPath>, recursive, localOnly)}; 2027 replaced it with a single
     * {@code TagConfigQuery}, which is not in the 8.3 SDK this module compiles against, so it is
     * built by name. Its {@code getChildren} flag is left at its default (false): true asks for the
     * children of each path instead of the path itself.
     */
    @SuppressWarnings("unchecked")
    private static CompletableFuture<List<TagConfigurationModel>> tagConfigs(
        TagProvider provider, List<TagPath> paths, boolean recursive, boolean localOnly) throws Exception {
        try {
            Method method;
            Object[] args;
            try {
                method = TagProvider.class.getMethod("getTagConfigsAsync", List.class, boolean.class, boolean.class);
                args = new Object[] {paths, recursive, localOnly};
            } catch (NoSuchMethodException notEightThree) {
                Class<?> queryType =
                    Class.forName("com.inductiveautomation.ignition.common.tags.config.model.TagConfigQuery");
                Object builder = queryType.getMethod("builder").invoke(null);
                Class<?> builderType = builder.getClass();
                builder = builderType.getMethod("tagPaths", List.class).invoke(builder, paths);
                builder = builderType.getMethod("recursive", boolean.class).invoke(builder, recursive);
                builder = builderType.getMethod("localPropsOnly", boolean.class).invoke(builder, localOnly);
                method = TagProvider.class.getMethod("getTagConfigsAsync", queryType);
                args = new Object[] {builderType.getMethod("build").invoke(builder)};
            }
            return (CompletableFuture<List<TagConfigurationModel>>) method.invoke(provider, args);
        } catch (InvocationTargetException e) {
            if (e.getCause() instanceof Exception cause) {
                throw cause;
            }
            throw e;
        }
    }

    /** The tag's configuration, or {@code null} when the platform returns none. */
    static TagConfigurationModel fetch(TagProvider provider, TagPath path, boolean recursive,
                                               boolean localOnly) throws Exception {
        List<TagConfigurationModel> models = tagConfigs(provider, new ArrayList<>(List.of(path)), recursive, localOnly)
            .get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
        return models == null || models.isEmpty() ? null : models.get(0);
    }

    /** The same for several tags in one read; not in the order asked. */
    static List<TagConfigurationModel> fetchAll(TagProvider provider, Collection<TagPath> paths, boolean recursive,
                                                boolean localOnly) throws Exception {
        // Mutable: the platform sorts the list in place.
        List<TagConfigurationModel> models = paths.isEmpty() ? null
            : tagConfigs(provider, new ArrayList<>(paths), recursive, localOnly).get(TIMEOUT_SECONDS, TimeUnit.SECONDS);
        return models == null ? List.of() : models.stream().filter(Objects::nonNull).toList();
    }

    /** What the tag inherits from its UDT definition as config JSON, without the identity keys; empty if nothing. */
    static JsonObject inheritedJson(TagPath path, TagConfigurationModel effective) {
        if (effective == null || effective.getInheritedConfiguration() == null) {
            return new JsonObject();
        }
        List<TagConfiguration> configs = TagUtilities.toTagConfiguration(path, effective.getInheritedConfiguration());
        JsonObject out = configs == null || configs.isEmpty() ? null
            : parseObject(TagJson.of(configs.get(0)));
        if (out == null) {
            return new JsonObject();
        }
        // The definition's own name and type are not the instance's.
        out.remove("name");
        out.remove("tagType");
        return out;
    }

    /** {@code over} laid on {@code base}, objects merged key by key and everything else replaced; neither is changed. */
    static JsonObject merge(JsonObject base, JsonObject over) {
        JsonObject out = base.deepCopy();
        for (var entry : over.entrySet()) {
            JsonElement existing = out.get(entry.getKey());
            if (existing != null && existing.isJsonObject() && entry.getValue().isJsonObject()) {
                out.add(entry.getKey(), merge(existing.getAsJsonObject(), entry.getValue().getAsJsonObject()));
            } else {
                out.add(entry.getKey(), entry.getValue().deepCopy());
            }
        }
        return out;
    }

    static String toJson(TagConfigurationModel model) throws Exception {
        return TagJson.of(model);
    }

    /**
     * One tag's configuration as the platform reads and writes it, without its children, so two documents
     * that differ only in how they were typed compare equal. {@code null} when it holds no tag.
     */
    private static JsonObject asStored(JsonObject config, TagPath parent) throws Exception {
        JsonObject copy = config.deepCopy();
        copy.remove("tags");
        JsonObject own = ExactNumbers.asText(copy);
        List<TagConfiguration> parsed = TagUtilities.toTagConfiguration(HandlerSupport.WHOLE_GSON.toJson(own), parent);
        JsonObject read = parsed == null || parsed.isEmpty() ? null
            : parseObject(TagJson.of(parsed.get(0)));
        return read == null ? null : ExactNumbers.asText(read);
    }

    /** The document with the numbers the platform would round written as text; unchanged when it has none. */
    private static String exact(String document) {
        JsonObject typed = parseObject(document);
        JsonObject sent = typed == null ? null : ExactNumbers.asText(typed);
        return sent == typed ? document : HandlerSupport.WHOLE_GSON.toJson(sent);
    }

    /** A path with no tag behind it comes back as a model of type Unknown, not as null. */
    static boolean isUnknown(String json) {
        return "Unknown".equals(tagTypeOf(json));
    }

    private static String tagTypeOf(String json) {
        JsonObject object = parseObject(json);
        return object != null && object.has("tagType") ? object.get("tagType").getAsString() : "Unknown";
    }

    /** {@code null} when the text is not exactly one JSON object. */
    static JsonObject parseObject(String text) {
        try {
            JsonElement element = JsonParser.parseString(text);
            return element.isJsonObject() ? element.getAsJsonObject() : null;
        } catch (JsonParseException e) {
            return null;
        }
    }

    /** SHA-256 hex of the text: the same configuration always yields the same signature. */
    static String signature(String text) {
        try {
            return HexFormat.of().formatHex(
                MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 is required of every JRE", e);
        }
    }

    /** A new tag name must be non-blank and free of the path delimiters. */
    static boolean validName(String name) {
        return name != null && !name.isBlank() && name.equals(name.strip())
            && name.indexOf('/') < 0 && name.indexOf('[') < 0 && name.indexOf(']') < 0;
    }

    /** Why an edited document may not be saved over this tag, or {@code null}. Rename and retype are separate acts. */
    static String identityProblem(JsonObject edited, String currentName, String currentType) {
        if (edited.has("name") && !currentName.equals(edited.get("name").getAsString())) {
            return "The name cannot change here; use rename";
        }
        if (edited.has("tagType") && !currentType.equals(edited.get("tagType").getAsString())) {
            return "The tag type cannot change";
        }
        return null;
    }

    /**
     * What is wrong with a number in this configuration that a whole-number tag or parameter cannot hold: the
     * platform would keep some other number without a word. {@code null} when nothing is. The data type can be
     * the UDT definition's, so what the tag inherits is read when there is a number not every type holds. One
     * bound to a UDT parameter is what the running gateway has resolved it to for this instance.
     */
    private static String rangeProblem(TagProvider provider, TagPath path, JsonObject config, boolean isWritten) throws Exception {
        String problem = propertyRangeProblem(config);
        if (problem != null) {
            return problem;
        }
        JsonElement value = config.get("value");
        if ((value == null || value.isJsonNull()) && misfit(config.get("parameters"), INT1) == null) {
            return null;
        }
        TagConfigurationModel effective = fetch(provider, path, false, false);
        JsonObject inherited = inheritedJson(path, effective);
        JsonObject merged = merge(inherited, config);
        if (merged.get("dataType") instanceof JsonObject binding && effective != null) {
            JsonObject current = parseObject(toJson(effective));
            JsonElement running = current == null ? null : merge(inherited, current).get("dataType");
            // A binding this very save changes is not the one the gateway has resolved.
            String type = binding.equals(running) ? Readings.property(provider, path, "DataType") : null;
            if (type != null) {
                merged.addProperty("dataType", type);
            }
        }
        // Named beside the value, the platform reads the value by it; but not one that is written.
        return rangeProblem(merged, true, isWritten || !(config.get("dataType") instanceof JsonPrimitive), isWritten || ValueTypes.usesValue(merged));
    }

    static String goodText(QualifiedValue read) {
        return read == null || !read.getQuality().isGood() || read.getValue() == null ? null : read.getValue().toString();
    }

    /**
     * What the gateway did not keep of the values sent, one sentence each: it answers Good and stores no value, or
     * another number, where it cannot hold the one it was given. {@code typed} and {@code stored} are the same
     * tag's configuration, children included. A value the stored one leaves out is not judged: the tag inherits it.
     */
    static List<String> valuesNotKept(JsonObject typed, JsonObject stored, String at) {
        return valuesNotKept(typed, stored, at, false, () -> true);
    }

    /**
     * {@code skipped}: the policy is Ignore, which leaves out all that an instance inside another is given.
     * {@code usesValue}: asked only when there is something to say about the value.
     */
    static List<String> valuesNotKept(JsonObject typed, JsonObject stored, String at, boolean skipped, BooleanSupplier usesValue) {
        List<String> out = new ArrayList<>();
        JsonObject sent = named(typed);
        JsonElement mine = sent.get("value");
        JsonElement theirs = stored.get("value");
        if (mine != null && mine.isJsonNull() && theirs != null && !theirs.isJsonNull()) {
            out.add("null was not kept: the gateway stored " + brief(theirs) + " for '" + at + "'");
        } else if (mine != null && !mine.isJsonNull() && theirs != null) {
            if (theirs.isJsonNull()) {
                out.add(brief(mine) + " was not kept: the gateway stored no value for '" + at + "'");
            } else if ((sent.get("dataType") instanceof JsonObject || isUnjudged(sent)) && ExactNumbers.isOther(mine, theirs)
                && !ValueTypes.isSameMoment(mine, theirs)) {
                // Any other number is stored as it is, so another one there is somebody else's save.
                out.add(brief(mine) + " was not kept: the gateway stored " + brief(theirs) + " for '" + at + "'");
            } else if (holdsNull(mine) && theirs instanceof JsonArray && !holdsNull(theirs)) {
                out.add(brief(mine) + " was not kept: the gateway stored " + brief(theirs) + " for '" + at + "', without the null");
            }
        }
        if (!out.isEmpty() && !usesValue.getAsBoolean()) {
            out.clear();
        }
        if (sent.get("parameters") instanceof JsonObject given) {
            JsonObject held = stored.get("parameters") instanceof JsonObject some ? some : new JsonObject();
            for (var entry : given.entrySet()) {
                if ("UdtInstance".equals(tagType(stored)) && (!skipped || stored.has("typeId"))
                    && ignoringCase(held, entry.getKey()) == null) {
                    out.add("parameter \"" + entry.getKey() + "\" of '" + at
                        + "' was not kept: its UDT definition has no such parameter");
                } else if (entry.getValue() instanceof JsonObject parameter && parameter.get("value") instanceof JsonNull
                    && ignoringCase(held, entry.getKey()) instanceof JsonObject kept && kept.get("value") instanceof JsonPrimitive now) {
                    out.add("null was not kept: the gateway stored " + brief(now) + " for parameter \"" + entry.getKey()
                        + "\" of '" + at + "'");
                } else if (entry.getValue() instanceof JsonObject parameter && parameter.get("value") instanceof JsonPrimitive value
                    && ignoringCase(held, entry.getKey()) instanceof JsonObject kept) {
                    JsonElement now = kept.get("value");
                    if (now == null || now.isJsonNull()) {
                        out.add(brief(value) + " was not kept: the gateway stored no value for parameter \"" + entry.getKey()
                            + "\" of '" + at + "'");
                    } else if (ExactNumbers.isOther(value, now)) {
                        out.add(brief(value) + " was not kept: the gateway stored " + now + " for parameter \"" + entry.getKey()
                            + "\" of '" + at + "'");
                    }
                }
            }
        }
        return out;
    }

    private static boolean holdsNull(JsonElement value) {
        return value instanceof JsonArray list && StreamSupport.stream(list.spliterator(), false).anyMatch(JsonElement::isJsonNull);
    }

    /** The same for the tags in it too: those that are there under the same name. */
    private static List<String> allNotKept(TagProvider provider, TagPath path, JsonObject typed, JsonObject stored, String at) {
        List<String> out = new ArrayList<>(valuesNotKept(typed, stored, at, false, () -> ValueTypes.usesValue(provider, path, typed, stored)));
        Map<String, JsonObject> there = byName(stored);
        for (JsonObject child : children(named(typed))) {
            JsonObject now = nameIn(child) == null ? null : there.get(nameIn(child).toLowerCase(Locale.ROOT));
            if (now != null) {
                out.addAll(allNotKept(provider, NewTags.childPath(path, nameIn(child)), child, now, at + "/" + nameIn(child)));
            }
        }
        return out;
    }

    /** The tag's own settings as the platform's parser reads them; what it was given when that cannot be done. */
    static JsonObject asRead(JsonObject tag) {
        try {
            JsonObject read = asStored(tag, parse("[default]"));
            return read == null ? tag : read;
        } catch (Exception e) {
            logger.debug("Could not read '{}' again to compare it: {}", nameIn(tag), e.toString());
            return tag;
        }
    }

    static List<JsonObject> children(JsonObject tag) {
        return tag.get("tags") instanceof JsonArray tags ? StreamSupport.stream(tags.spliterator(), false)
            .filter(JsonObject.class::isInstance).map(JsonElement::getAsJsonObject).toList() : List.of();
    }

    /** Its children by name in lower case, as the platform finds one whatever its case. */
    static Map<String, JsonObject> byName(JsonObject tag) {
        Map<String, JsonObject> out = new HashMap<>();
        children(tag).stream().filter(each -> nameIn(each) != null)
            .forEach(each -> out.putIfAbsent(nameIn(each).toLowerCase(Locale.ROOT), each));
        return out;
    }

    /** A value as a sentence can hold it. */
    static String brief(JsonElement value) {
        String text = value.toString();
        return text.length() <= MAX_SHOWN ? text : text.substring(0, MAX_SHOWN) + "…";
    }

    private static final int MAX_SHOWN = 80;

    private static String tagType(JsonObject config) {
        return config.get("tagType") instanceof JsonPrimitive type ? type.getAsString() : null;
    }

    static JsonElement ignoringCase(JsonObject object, String key) {
        return object.entrySet().stream().filter(each -> each.getKey().equalsIgnoreCase(key))
            .map(Map.Entry::getValue).findFirst().orElse(null);
    }

    /**
     * The same for a tag just saved. A changed parameter of an instance can change its members' data types, and with
     * them the overrides they hold, so those are compared too.
     */
    private static List<String> savedValuesNotKept(TagProvider provider, TagPath path, JsonObject edited, String now)
            throws Exception {
        boolean instance = now != null && "UdtInstance".equals(tagTypeOf(now))
            && (holdsUnjudgedValue(edited) || holdsNullValue(edited));
        JsonObject stored = now == null ? null
            : instance ? parseObject(toJson(fetch(provider, path, true, true))) : parseObject(now);
        if (stored == null) {
            return List.of();
        }
        List<String> out = new ArrayList<>(allNotKept(provider, path, edited, stored, path.getItemName()));
        out.addAll(holdsNullValue(edited) ? NewTags.nullsNotKept(provider, path, edited, stored) : List.of());
        return out;
    }

    private static boolean holdsNullValue(JsonObject typed) {
        JsonObject tag = named(typed);
        return tag.get("value") instanceof JsonNull || children(tag).stream().anyMatch(TagRouteHandler::holdsNullValue);
    }

    static String nameIn(JsonElement tag) {
        return tag instanceof JsonObject object && object.get("name") instanceof JsonPrimitive name
            ? name.getAsString() : null;
    }

    static boolean holdsUnjudgedValue(JsonObject typed) {
        JsonObject tag = named(typed);
        return isUnjudged(tag) || holdsUntypedParameter(tag)
            || children(tag).stream().anyMatch(TagRouteHandler::holdsUnjudgedValue);
    }

    /** Whether it holds a value that not every type holds, and names no data type for it. */
    static boolean isUnjudged(JsonObject tag) {
        return !(tag.get("dataType") instanceof JsonPrimitive)
            && (misfit(tag.get("value"), INT1) != null || ValueTypes.plus(tag.get("value")) != null);
    }

    /** The platform takes a parameter with a value and no data type for an Integer, whatever the definition says. */
    private static boolean holdsUntypedParameter(JsonObject tag) {
        return tag.get("parameters") instanceof JsonObject parameters && parameters.entrySet().stream()
            .anyMatch(each -> each.getValue() instanceof JsonObject parameter
                && parameter.get("value") instanceof JsonPrimitive && isUnnamed(parameter.get("dataType")));
    }

    /** Answer {@code ok: false} with these sentences among the results, for a write the platform called Good. */
    static void sayNotKept(JsonObject result, List<String> lost) {
        if (lost.isEmpty()) {
            return;
        }
        result.addProperty("ok", false);
        result.addProperty("notKept", true);
        lost.forEach(result.getAsJsonArray("results")::add);
    }

    static String rangeProblem(JsonObject config) {
        return rangeProblem(config, true, false, true);
    }

    /** The same for tags about to be made, their children included, where the document names a value's data type. */
    static String newTagsRangeProblem(String document) {
        JsonObject config = parseObject(document);
        return config == null ? null : newTagsRangeProblem(config);
    }

    static String newTagsRangeProblem(JsonObject typed) {
        JsonObject config = named(typed);
        String problem = propertyRangeProblem(config);
        if (problem == null) {
            problem = rangeProblem(config, false, config.has(BROUGHT_TO), ValueTypes.usesValue(config));
        }
        return problem != null ? problem
            : eachRangeProblem(config, "tags", "tag", TagRouteHandler::newTagsRangeProblem);
    }

    /**
     * The configuration with its own keys spelled as the platform's, which reads them whatever their case and keeps
     * the last of two that differ only in it.
     */
    static JsonObject named(JsonObject typed) {
        if (typed == null) {
            return null;
        }
        JsonObject out = new JsonObject();
        for (var entry : typed.entrySet()) {
            String name = NAMES.get(entry.getKey());
            if (name == null) {
                Property<?> known = TagPropertyDirectory.getInstance().locate(entry.getKey());
                name = known == null ? entry.getKey() : known.getName();
                if (known != null) {
                    NAMES.put(name, name);
                }
            }
            out.add(name, entry.getValue());
        }
        return out;
    }

    /** The platform's own spellings, which most documents have: its look-up is slow for the thousands of tags in one. */
    private static final Map<String, String> NAMES = new ConcurrentHashMap<>();

    /**
     * What is wrong with a number given for one of the tag's own properties, or its alarms'. The types are the ones
     * the platform parses the document with, whether or not the property applies to the tag as it is set.
     */
    private static String propertyRangeProblem(JsonObject config) {
        String problem = propertyRangeProblem(config, TagPropertyDirectory.getInstance()::locate);
        return problem != null ? problem : eachRangeProblem(config, "alarms", "alarm",
            alarm -> propertyRangeProblem(alarm, WellKnownAlarmPropertyDirectory::get));
    }

    private static String propertyRangeProblem(JsonObject config, Function<String, Property<?>> properties) {
        return config.entrySet().stream()
            .map(each -> propertyRangeProblem(properties.apply(each.getKey()), each.getValue()))
            .filter(Objects::nonNull).findFirst().orElse(null);
    }

    private static String propertyRangeProblem(Property<?> property, JsonElement value) {
        Range range = property == null ? null : WHOLE_PROPERTIES.get(property.getType());
        String problem = range == null ? null : rangeProblem(value, range);
        return problem == null ? null : property.getName() + ": " + problem;
    }

    /** The first problem in this list of the configuration's, saying which one of them it is in. */
    private static String eachRangeProblem(JsonObject config, String key, String called,
                                           Function<JsonObject, String> check) {
        if (config.get(key) instanceof JsonArray list) {
            for (JsonElement each : list) {
                String problem = each instanceof JsonObject object ? check.apply(object) : null;
                if (problem != null) {
                    return called + " " + named(each.getAsJsonObject()).get("name") + ", " + problem;
                }
            }
        }
        return null;
    }

    /** What is wrong with a number written to {@code tag.property} or {@code tag/Alarms/name.property}. */
    private static String writtenPropertyProblem(TagPath path, JsonElement value) {
        // A UDT parameter may have the name of a tag property.
        if (path.getProperty() == null || "Parameters".equalsIgnoreCase(path.getItemName())) {
            return null;
        }
        String name = path.getProperty().getName();
        Property<?> property = TagPropertyDirectory.getInstance().locate(name);
        // The parent can also be a folder that somebody called Alarms.
        if (property == null && "Alarms".equalsIgnoreCase(path.getParentPath().getItemName())) {
            property = WellKnownAlarmPropertyDirectory.get(name);
        }
        return propertyRangeProblem(property, value);
    }

    /** In a document that is about to be judged, the type that the tag's definition has for a value whose type it does not name. */
    static final String BROUGHT_TO = " dataType";

    /**
     * {@code inherited}: the configuration holds what the tag inherits, so a type it does not name is the default.
     * {@code isBrought}: see {@link ValueTypes#problem}.
     */
    private static String rangeProblem(JsonObject config, boolean inherited, boolean isBrought, boolean usesValue) {
        String problem = usesValue ? valueRangeProblem(config.has(BROUGHT_TO) ? config.get(BROUGHT_TO) : config.get("dataType"),
            config.get("value"), inherited, isBrought) : null;
        if (problem == null && config.get("parameters") instanceof JsonObject parameters) {
            for (var entry : parameters.entrySet()) {
                // entrySet, not asMap: the gateway's own gson-2.8.9 is the one loaded, and it has no asMap.
                if (entry.getValue() instanceof JsonObject parameter
                    && isWholeParameter(parameter.get("dataType"), inherited)) {
                    problem = rangeProblem(parameter.get("value"), INT8);
                    if (problem != null) {
                        return "parameter \"" + entry.getKey() + "\": " + problem;
                    }
                }
            }
        }
        return problem;
    }

    private static String valueRangeProblem(JsonElement dataType, JsonElement value, boolean inherited, boolean isBrought) {
        String type = isUnnamed(dataType) ? inherited ? "Int4" : null
            // One bound to a UDT parameter is an object, and here nothing could say what it comes to.
            : dataType instanceof JsonPrimitive named ? named.getAsString() : null;
        if (type == null) {
            return null;
        }
        Range range = wholeRange(type, value);
        String problem = range == null ? null : rangeProblem(value, range);
        return problem != null ? problem : ValueTypes.problem(type, value, isBrought);
    }

    /** {@code type} in lower case, as int4. */
    static String wholeProblem(String type, JsonElement value) {
        return rangeProblem(value, WHOLE_NUMBERS.get("I" + type.substring(1)));
    }

    /** What a tag of this type holds; {@code null} when it is not a whole number, or the value not one to judge. */
    static Range wholeRange(String type, JsonElement value) {
        // Text for an array as a whole is no number to judge; the text in one is.
        return type.endsWith("Array") && value instanceof JsonPrimitive text && text.isString()
            ? null : WHOLE_NUMBERS.get(type.replace("Array", ""));
    }

    /** Whether the platform keeps the parameter as an Integer, which is 64 bits. */
    private static boolean isWholeParameter(JsonElement dataType, boolean inherited) {
        if (isUnnamed(dataType)) {
            return inherited;
        }
        if (!(dataType instanceof JsonPrimitive named)) {
            return false;
        }
        try {
            // The platform's own lookup, which ignores case.
            DataTypeClass type = TypeUtilities.coerceGeneric(named.getAsString(), DataTypeClass.class);
            return type == DataTypeClass.Integer;
        } catch (ClassCastException e) {
            // What it does with a name it does not have, such as Long, Double or Int4.
            return true;
        }
    }

    static boolean isUnnamed(JsonElement dataType) {
        return dataType == null || dataType.isJsonNull();
    }

    private static String rangeProblem(JsonElement value, Range range) {
        // An object is a binding, and what it comes to is not known here.
        JsonPrimitive misfit = value instanceof JsonObject ? null : misfit(value, range);
        if (misfit == null) {
            return null;
        }
        return misfit + (isNotWhole(misfit) ? " is not a whole number, and only those are kept here"
            : " is too long for a whole number here") + ": the range is " + range.min() + " to " + range.max();
    }

    /** The least and the most a whole-number type holds. */
    record Range(BigDecimal min, BigDecimal max) {
        static Range of(long min, long max) {
            return new Range(BigDecimal.valueOf(min), BigDecimal.valueOf(max));
        }
    }

    static final Range INT1 = Range.of(Byte.MIN_VALUE, Byte.MAX_VALUE);
    static final Range INT8 = Range.of(Long.MIN_VALUE, Long.MAX_VALUE);

    static final Map<String, Range> WHOLE_NUMBERS = Map.of(
        "Int1", INT1,
        "Int2", Range.of(Short.MIN_VALUE, Short.MAX_VALUE),
        "Int4", Range.of(Integer.MIN_VALUE, Integer.MAX_VALUE),
        "Int8", INT8);

    /** The same ranges by the Java type of a tag's or an alarm's property. */
    private static final Map<Class<?>, Range> WHOLE_PROPERTIES = Map.of(
        Short.class, WHOLE_NUMBERS.get("Int2"),
        Integer.class, WHOLE_NUMBERS.get("Int4"),
        Long.class, INT8);

    /** The first number or text in it that is not a whole number in the range, or {@code null}. */
    static JsonPrimitive misfit(JsonElement element, Range range) {
        // Only what gson-2.8.9 has (no asMap, no asList): the gateway's own gson is the one this class runs against.
        if (element instanceof JsonObject object) {
            return firstMisfit(object.entrySet().stream().map(Map.Entry::getValue), range);
        }
        if (element instanceof JsonArray array) {
            return firstMisfit(StreamSupport.stream(array.spliterator(), false), range);
        }
        if (!(element instanceof JsonPrimitive primitive) || primitive.isBoolean()) {
            return null;
        }
        try {
            BigDecimal number = ValueTypes.asNumber(primitive.getAsString());
            return isNotWhole(primitive) || number.compareTo(range.min()) < 0 || number.compareTo(range.max()) > 0
                ? primitive : null;
        } catch (NumberFormatException e) {
            // Text that is no number, or one too long for Gson to read.
            return primitive;
        }
    }

    private static JsonPrimitive firstMisfit(Stream<JsonElement> elements, Range range) {
        return elements.map(each -> misfit(each, range)).filter(Objects::nonNull).findFirst().orElse(null);
    }

    /** Whether it holds a number, or text the platform reads as one, that does not fit every whole number type. */
    private static boolean holdsUnjudgedNumber(JsonElement element) {
        if (element instanceof JsonObject object) {
            return object.entrySet().stream().map(Map.Entry::getValue).anyMatch(TagRouteHandler::holdsUnjudgedNumber);
        }
        if (element instanceof JsonArray array) {
            return StreamSupport.stream(array.spliterator(), false).anyMatch(TagRouteHandler::holdsUnjudgedNumber);
        }
        JsonPrimitive misfit = misfit(element, INT1);
        if (misfit == null || misfit.isNumber()) {
            return misfit != null;
        }
        try {
            // Its own reading: "7 days" is 7 and "true" is 1. It takes no space or plus sign in front.
            TypeUtilities.coerce(misfit.getAsString().strip().replaceFirst("^\\+", ""), Long.class);
            return true;
        } catch (ClassCastException e) {
            return false;
        }
    }

    /** 4.7, but not 4.0; and any other text than a whole number's digits. */
    private static boolean isNotWhole(JsonPrimitive number) {
        if (number.isString()) {
            BigDecimal read = ValueTypes.number(number.getAsString());
            return read == null || read.stripTrailingZeros().scale() > 0;
        }
        try {
            return number.getAsBigDecimal().stripTrailingZeros().scale() > 0;
        } catch (NumberFormatException e) {
            return false;
        }
    }

    /**
     * The policy for a move or copy: the named one, else Rename for a copy into
     * the tag's own folder (a duplicate), else Abort.
     */
    static CollisionPolicy moveCollisionPolicy(String name, boolean duplicate) {
        if (name == null || name.isBlank()) {
            return duplicate ? CollisionPolicy.Rename : CollisionPolicy.Abort;
        }
        return collisionPolicy(name);
    }

    private static final Set<String> IMPORT_FORMATS = Set.of("json", "xml");

    private static final Set<String> CATEGORIES =
        Set.of("core", "value", "numeric", "meta", "security", "scripting", "alarms", "history", "parameters");

    private static final String CATEGORY_PREFIX = "tags.editing.category.";

    private static JsonObject describe(ConfigurationPropertyModel model, Property<?> property) {
        JsonObject row = new JsonObject();
        row.addProperty("name", property.getName());
        row.addProperty("type", property.getType().getSimpleName());
        row.add("default", plain(property.getDefaultValue()));
        Optional<? extends Collection<?>> allowed = allowedValues(model, property);
        if (allowed.isPresent()) {
            JsonArray values = new JsonArray();
            for (Object value : allowed.get()) {
                values.add(plain(value));
            }
            row.add("allowedValues", values);
        } else {
            row.add("allowedValues", com.google.gson.JsonNull.INSTANCE);
        }
        String category = "other";
        String label = null;
        if (property instanceof DescriptiveProperty<?> descriptive) {
            category = categoryOf(descriptive.getCategory() == null ? null : descriptive.getCategory().getKey());
            String shown = descriptive.getDisplayName() == null ? null : descriptive.getDisplayName().toString();
            // An unresolved key renders as ¿key?; the frontend supplies those labels.
            label = shown == null || shown.startsWith("¿") ? null : shown;
        }
        row.addProperty("category", category);
        row.addProperty("label", label);
        return row;
    }

    private static <T> Optional<Collection<T>> allowedValues(ConfigurationPropertyModel model, Property<T> property) {
        return model.getAllowedValues(property);
    }

    static String categoryOf(String key) {
        if (key != null && key.startsWith(CATEGORY_PREFIX)) {
            String name = key.substring(CATEGORY_PREFIX.length());
            if (CATEGORIES.contains(name)) {
                return name;
            }
        }
        return "other";
    }

    /** A property value as plain JSON: enums by name, a qualified value as its value, the rest as text. */
    static JsonElement plain(Object value) {
        if (value == null) {
            return com.google.gson.JsonNull.INSTANCE;
        }
        if (value instanceof QualifiedValue qualified) {
            return plain(qualified.getValue());
        }
        if (value instanceof Boolean b) {
            return new JsonPrimitive(b);
        }
        if (value instanceof Number n) {
            double d = n.doubleValue();
            return Double.isNaN(d) || Double.isInfinite(d) ? new JsonPrimitive(n.toString()) : new JsonPrimitive(n);
        }
        if (value instanceof Enum<?> e) {
            return new JsonPrimitive(e.name());
        }
        return new JsonPrimitive(value.toString());
    }

    private static Object noProvider(HttpServletResponse resp, TagPath path) {
        return HandlerSupport.error(resp, HttpServletResponse.SC_NOT_FOUND,
            "No tag provider '" + path.getSource() + "'");
    }

    private static Object noTag(HttpServletResponse resp, String path) {
        return HandlerSupport.error(resp, HttpServletResponse.SC_NOT_FOUND, "No tag at '" + path + "'");
    }

    static String rootMessage(Throwable e) {
        Throwable root = e;
        while (root.getCause() != null && root.getCause() != root) {
            root = root.getCause();
        }
        return root.getMessage() == null ? root.getClass().getSimpleName() : root.getMessage();
    }

    private static Object badPath(HttpServletResponse resp) {
        return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_REQUEST,
            "Not a valid tag path; expected [provider]folder/tag");
    }

    /** CSRF plus the live execution switch — null when the request may proceed. */
    private static Object mutationGate(RequestContext req, HttpServletResponse resp) {
        Object csrf = HandlerSupport.enforceCsrf(req, resp);
        if (csrf != null) {
            return csrf;
        }
        if (!ExecPolicy.executionEnabled()) {
            return HandlerSupport.error(resp, HttpServletResponse.SC_FORBIDDEN,
                "Script execution is disabled on this gateway (" + ExecPolicy.PROP_ENABLED
                    + "=false), and changing tags here is the same kind of thing.");
        }
        return null;
    }

    private void audit(RequestContext req, String target, String detail) {
        ExecAudit audit = audits.get();
        if (audit == null) {
            return;
        }
        String username = SessionSecurity.authenticatedUser(req)
            .map(u -> u.getUserName())
            .orElse("unknown");
        audit.record(username, req.getRequest().getRemoteAddr(), "", target, detail);
    }

    /** {@code null} when the text does not parse, never an exception. */
    static TagPath parse(String text) {
        if (text == null || text.isBlank()) {
            return null;
        }
        try {
            return TagPathParser.parseSafe(text);
        } catch (RuntimeException e) {
            return null;
        }
    }

    private static List<TagPath> parseAll(List<String> texts) {
        List<TagPath> out = new ArrayList<>(texts.size());
        for (String text : texts) {
            TagPath path = parse(text);
            if (path == null) {
                return null;
            }
            out.add(path);
        }
        return out;
    }

    private static <T> T readBody(RequestContext req, Class<T> type) throws IOException {
        try {
            return HandlerSupport.GSON.fromJson(req.readBody(), type);
        } catch (JsonParseException e) {
            return null;
        }
    }

    static CollisionPolicy collisionPolicy(String name) {
        // Abort is the safe default: a create must not overwrite by accident.
        if (name == null) {
            return CollisionPolicy.Abort;
        }
        for (CollisionPolicy policy : CollisionPolicy.values()) {
            if (policy.name().equalsIgnoreCase(name)) {
                return policy;
            }
        }
        return CollisionPolicy.Abort;
    }

    private static Object qualityResult(HttpServletResponse resp, List<QualityCode> codes) {
        JsonArray out = new JsonArray();
        boolean allGood = true;
        for (QualityCode code : codes) {
            out.add(code.toString());
            allGood &= code.isGood();
        }
        JsonObject body = new JsonObject();
        body.addProperty("ok", allGood);
        body.add("results", out);
        return body;
    }

    private static Object failure(HttpServletResponse resp, String message, Exception e) {
        logger.debug("{}: {}", message, e.toString());
        return HandlerSupport.error(resp, HttpServletResponse.SC_BAD_GATEWAY, message + ": " + rootMessage(e));
    }

    /** A tag value as plain JSON; anything without a JSON shape is its string form. */
    private static JsonElement jsonValue(Object value) {
        if (value == null) {
            return com.google.gson.JsonNull.INSTANCE;
        }
        if (value instanceof Boolean b) {
            return new com.google.gson.JsonPrimitive(b);
        }
        if (value instanceof Number n) {
            // Beyond 2^53 a JSON number silently rounds in the browser; see
            // DbQueryRouteHandler.MAX_SAFE_INTEGER.
            if (!(n instanceof Double || n instanceof Float)
                && Math.abs(n.longValue()) > DbQueryRouteHandler.MAX_SAFE_INTEGER) {
                return new com.google.gson.JsonPrimitive(n.toString());
            }
            return new com.google.gson.JsonPrimitive(n);
        }
        return new com.google.gson.JsonPrimitive(value.toString());
    }

    /** The Java object a JSON primitive stands for. */
    static Object plainValue(JsonElement element) {
        if (element.isJsonNull()) {
            return null;
        }
        com.google.gson.JsonPrimitive primitive = element.getAsJsonPrimitive();
        if (primitive.isBoolean()) {
            return primitive.getAsBoolean();
        }
        if (primitive.isNumber()) {
            BigDecimal number = primitive.getAsBigDecimal();
            try {
                return number.intValueExact();
            } catch (ArithmeticException notInt) {
                // An Int8 holds whole numbers a double rounds.
                try {
                    return number.longValueExact();
                } catch (ArithmeticException notLong) {
                    return number.doubleValue();
                }
            }
        }
        return primitive.getAsString();
    }

    private static final class PathsRequest {
        List<String> paths;
    }

    private static final class WriteRequest {
        String path;
        JsonElement value;
    }

    private static final class SaveRequest {
        String path;
        String json;
        String signature;
    }

    private static final class ModelRequest {
        String path;
        String json;
    }

    private static final class RenameRequest {
        String path;
        String newName;
    }

    private static final class MoveRequest {
        List<String> paths;
        String destination;
        Boolean copy;
        String collision;
    }

    private static final class ImportRequest {
        String basePath;
        String content;
        String format;
        String collision;
    }

    private static final class CreateRequest {
        String basePath;
        String json;
        String collision;
    }
}
