package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.child;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.children;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.fetch;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.holdsUnjudgedValue;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.ignoringCase;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.isOtherNumber;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.isUnjudged;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.nameIn;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.named;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.parse;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.parseObject;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.model.values.QualifiedValue;
import com.inductiveautomation.ignition.common.model.values.QualityCode;
import com.inductiveautomation.ignition.common.tags.config.CollisionPolicy;
import com.inductiveautomation.ignition.common.tags.config.TagConfigurationModel;
import com.inductiveautomation.ignition.common.tags.model.SecurityContext;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The values a create or an import gives tags with no data type named for them, such as a new UDT instance's own
 * value for a member. The platform answers Good whatever it makes of them. They are judged before the write where a
 * definition on the gateway says what they are ({@link #rangeProblem}), and compared with what the gateway holds and
 * reads after it ({@link #checkKept}).
 */
final class NewTags {

    private static final Logger logger = LoggerFactory.getLogger(NewTags.class);

    /**
     * A top-level tag of the document, without the values the write leaves out. {@code renamed}: another tag has its
     * name and the policy is Rename, so this one gets a new name.
     */
    private record Tag(JsonObject json, boolean renamed) {
    }

    /** A value to look for on the gateway. {@code stored}: the tag's configuration has it as it was sent. */
    private record Value(TagPath path, String at, JsonElement sent, boolean stored) {
    }

    private final TagProvider provider;
    private final TagPath base;
    private final List<Tag> tags;

    private NewTags(TagProvider provider, TagPath base, List<Tag> tags) {
        this.provider = provider;
        this.base = base;
        this.tags = tags;
    }

    // ---- before the write ------------------------------------------------------------------------------------------

    /**
     * What is wrong with a number in this document that a whole-number tag or parameter cannot hold; {@code null}
     * when nothing is, or when nothing says yet what type it is for.
     */
    static String rangeProblem(TagProvider provider, TagPath base, String document, CollisionPolicy policy) {
        JsonObject config = parseObject(document);
        // A definition in the same document can change what the one on the gateway says.
        if (config != null && provider != null && holdsUnjudgedValue(config) && !definesTypes(config)) {
            try {
                config = new Definitions(provider, policy).fillIn(config, base);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (Exception e) {
                // Not a refusal: what the gateway holds is compared with what was sent after the write.
                logger.debug("Could not read the UDT definitions for tags under '{}': {}", base, e.toString());
            }
        }
        return config == null ? null : TagRouteHandler.newTagsRangeProblem(config);
    }

    /**
     * The document as it is about to be sent. Read before the write: with Abort and Ignore, what a tag that is there
     * already holds is not what was sent, and afterwards nothing tells the two apart.
     */
    static NewTags of(TagProvider provider, TagPath base, String document, CollisionPolicy policy) {
        JsonObject root = parseObject(document);
        List<Tag> tags = new ArrayList<>();
        // Ignore leaves out every value of a new instance's members, those that fit included: they are there as soon
        // as the instance is.
        if (root != null && (policy == CollisionPolicy.Ignore || holdsUnjudgedValue(root))) {
            for (JsonObject tag : topTags(root)) {
                JsonObject held = policy == CollisionPolicy.Overwrite || policy == CollisionPolicy.MergeOverwrite
                    ? null : heldAt(provider, base, tag);
                boolean renamed = policy == CollisionPolicy.Rename && held != null;
                tags.add(new Tag(renamed ? tag : withoutHeld(tag, held), renamed));
            }
        }
        return new NewTags(provider, base, tags);
    }

    private static JsonObject heldAt(TagProvider provider, TagPath base, JsonObject tag) {
        try {
            return nameIn(tag) == null ? null : stored(provider, childPath(base, nameIn(tag)));
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (Exception e) {
            // Taken for new.
            logger.debug("Could not read '{}' before writing it: {}", nameIn(tag), e.toString());
        }
        return null;
    }

    /** The document's tags: those of an export's {@code tags} list, or the one it is. */
    private static List<JsonObject> topTags(JsonObject document) {
        JsonObject root = named(document);
        return root.has("name") ? List.of(root) : children(root);
    }

    /** {@code tag} without the values of those of its tags that {@code held} has. */
    private static JsonObject withoutHeld(JsonObject tag, JsonObject held) {
        if (held == null) {
            return tag;
        }
        JsonObject out = named(tag);
        out.remove("value");
        out.remove("parameters");
        JsonArray tags = new JsonArray();
        children(out).forEach(each -> tags.add(withoutHeld(each, child(held, nameIn(each)))));
        out.add("tags", tags);
        return out;
    }

    private static boolean definesTypes(JsonObject typed) {
        JsonObject tag = named(typed);
        return "UdtType".equals(text(tag.get("tagType"))) || children(tag).stream().anyMatch(NewTags::definesTypes);
    }

    // ---- after the write -------------------------------------------------------------------------------------------

    /** Add what the gateway did not keep to the write's answer; the write itself has happened. */
    void checkKept(JsonObject result, List<QualityCode> codes) {
        if (tags.isEmpty()) {
            return;
        }
        try {
            TagRouteHandler.sayNotKept(result, notKept(codes));
        } catch (Exception e) {
            if (e instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            logger.warn("Wrote tags under '{}', but reading them back failed", base, e);
            result.addProperty("warning", "Reading them back afterwards failed: " + TagRouteHandler.rootMessage(e));
        }
    }

    private List<String> notKept(List<QualityCode> codes) throws Exception {
        // Rename answers Good("folder/the new name") for each tag it renamed, in the document's order.
        Iterator<String> newPaths = codes.stream().filter(QualityCode::isGood).map(QualityCode::getDiagnosticMessage)
            .filter(Objects::nonNull).toList().iterator();
        List<String> out = new ArrayList<>();
        List<Value> values = new ArrayList<>();
        for (Tag tag : tags) {
            String name = nameIn(tag.json());
            TagPath path = tag.renamed() && newPaths.hasNext() ? parse("[" + base.getSource() + "]" + newPaths.next())
                : name == null ? null : childPath(base, name);
            JsonObject stored = stored(provider, path);
            if (stored != null) {
                out.addAll(TagRouteHandler.valuesNotKept(tag.json(), stored, path.getItemName()));
                collect(tag.json(), stored, path, path.getItemName(), values);
            }
        }
        out.addAll(misread(values));
        return out;
    }

    /** The values that the comparison of the two configurations does not settle. */
    private static void collect(JsonObject typed, JsonObject stored, TagPath path, String at, List<Value> out) {
        JsonObject tag = named(typed);
        JsonElement sent = tag.get("value");
        JsonElement kept = stored.get("value");
        if (sent != null && !sent.isJsonNull() && !sent.isJsonObject()) {
            // With another number stored for a bound data type, or no value, valuesNotKept has said so.
            if (kept == null || isUnjudged(tag) && !kept.isJsonNull()
                && !(tag.get("dataType") instanceof JsonObject && isOtherNumber(sent, kept))) {
                out.add(new Value(path, at, sent, kept != null));
            }
        }
        for (JsonObject child : children(tag)) {
            String name = nameIn(child);
            JsonObject now = child(stored, name);
            if (now != null) {
                collect(child, now, childPath(path, name), at + "/" + name, out);
            }
        }
    }

    /**
     * Those the tag does not have: the platform stores 3.0E9 in a member whose Int4 comes from a UDT parameter, and
     * reads 0. The type is what the running tag says it is.
     */
    private List<String> misread(List<Value> values) throws Exception {
        if (values.isEmpty()) {
            return List.of();
        }
        List<TagPath> paths = new ArrayList<>();
        values.forEach(each -> paths.add(parse(each.path().toStringFull() + ".DataType")));
        values.forEach(each -> paths.add(each.path()));
        List<QualifiedValue> read = provider.readAsync(paths, SecurityContext.systemContext())
            .get(TagRouteHandler.TIMEOUT_SECONDS, TimeUnit.SECONDS);
        List<String> out = new ArrayList<>();
        for (int i = 0; i < values.size(); i++) {
            Value value = values.get(i);
            String type = TagRouteHandler.goodText(read.get(i));
            QualifiedValue reading = read.get(values.size() + i);
            TagRouteHandler.Range range = type == null ? null : TagRouteHandler.wholeRange(type, value.sent());
            JsonPrimitive misfit = range == null ? null : TagRouteHandler.misfit(value.sent(), range);
            if (misfit != null) {
                out.add(misfit + " was not kept: '" + value.at() + "' is " + type + ", which holds whole numbers from "
                    + range.min() + " to " + range.max());
            } else if ((type == null || !value.stored()) && reading.getQuality().isGood()
                && isOther(value.sent(), TagRouteHandler.plain(reading.getValue()))) {
                // A parameter that names no data type, such as Double, or a value left out. A UDT definition's own
                // member has no reading.
                out.add(value.sent() + " was not kept: the gateway reads " + TagRouteHandler.plain(reading.getValue())
                    + " for '" + value.at() + "'");
            }
        }
        return out;
    }

    private static boolean isOther(JsonElement sent, JsonElement read) {
        return isOtherNumber(sent, read) || sent instanceof JsonPrimitive mine && read instanceof JsonPrimitive theirs
            && (mine.isString() && theirs.isString() || mine.isBoolean() && theirs.isBoolean()) && !mine.equals(theirs);
    }

    // ---- shared ---------------------------------------------------------------------------------------------------

    private static TagPath childPath(TagPath parent, String name) {
        return parse(parent.toStringFull() + (parent.toStringPartial().isEmpty() ? "" : "/") + name);
    }

    /** A tag's own configuration with everything under it; {@code null} when there is none. */
    private static JsonObject stored(TagProvider provider, TagPath path) throws Exception {
        return config(path == null ? null : fetch(provider, path, true, true));
    }

    private static JsonObject config(TagConfigurationModel model) throws Exception {
        String json = model == null ? null : TagRouteHandler.toJson(model);
        return json == null || TagRouteHandler.isUnknown(json) ? null : parseObject(json);
    }

    private static String text(JsonElement element) {
        return element instanceof JsonPrimitive primitive ? primitive.getAsString() : null;
    }

    /** Fills in, for the check only, the data types that the UDT definitions on the gateway give an instance's values. */
    private static final class Definitions {
        private static final Pattern PARAMETER = Pattern.compile("\\{([^{}]+)}");
        private final TagProvider provider;
        private final CollisionPolicy policy;
        private final Map<String, JsonObject> read = new HashMap<>();

        Definitions(TagProvider provider, CollisionPolicy policy) {
            this.provider = provider;
            this.policy = policy;
        }

        JsonObject fillIn(JsonObject document, TagPath base) throws Exception {
            JsonObject root = named(document);
            return root.has("name") ? tag(root, base, null, null) : withChildren(root, base, null, null);
        }

        private JsonObject withChildren(JsonObject tag, TagPath at, TagPath definition, JsonObject parameters)
                throws Exception {
            JsonArray tags = new JsonArray();
            for (JsonObject child : children(tag)) {
                tags.add(tag(named(child), at, definition, parameters));
            }
            tag.add("tags", tags);
            return tag;
        }

        /**
         * {@code within}: the definition's tag that the parent is made from, or null. {@code parameters}: those of the
         * instance it is directly in, or null when they are not known, as those of an instance inside another are not.
         */
        private JsonObject tag(JsonObject tag, TagPath parent, TagPath within, JsonObject parameters) throws Exception {
            String name = nameIn(tag);
            TagPath at = name == null ? null : childPath(parent, name);
            if (at == null || !holdsUnjudgedValue(tag)) {
                return tag;
            }
            TagPath definition = within == null ? null : childPath(within, name);
            JsonObject given = "Folder".equals(text(tag.get("tagType"))) ? parameters : null;
            String typeId = text(tag.get("typeId"));
            if (definition == null && typeId != null && !typeId.isEmpty() && isMadeAnew(at)) {
                String own = "[" + at.getSource() + "]";
                String type = typeId.startsWith(own) ? typeId.substring(own.length()) : typeId;
                definition = parse(own + (type.startsWith("_types_/") ? "" : "_types_/") + type);
                given = parameters(tag, definition);
            }
            if (definition != null && isUnjudged(tag) && read(definition).has("tagType")) {
                String type = dataType(tag.get("dataType") instanceof JsonObject binding ? binding
                    : read(definition).get("dataType"), parameters);
                if (type != null) {
                    tag.addProperty("dataType", type);
                }
            }
            return withChildren(tag, at, definition, given);
        }

        /** Whether the write makes it from the document alone: what is there already can have data types of its own. */
        private boolean isMadeAnew(TagPath at) throws Exception {
            return policy == CollisionPolicy.Overwrite || policy == CollisionPolicy.Rename || stored(provider, at) == null;
        }

        /** The instance's own parameters, and the definition's for those it does not give. */
        private JsonObject parameters(JsonObject instance, TagPath definition) throws Exception {
            JsonObject out = instance.get("parameters") instanceof JsonObject own ? own.deepCopy() : new JsonObject();
            if (read(definition).get("parameters") instanceof JsonObject defaults) {
                for (var each : defaults.entrySet()) {
                    if (ignoringCase(out, each.getKey()) == null) {
                        out.add(each.getKey(), each.getValue());
                    }
                }
            }
            return out;
        }

        /** The definition's tag with what it inherits itself; empty when there is none. */
        private JsonObject read(TagPath path) throws Exception {
            JsonObject known = path == null ? new JsonObject() : read.get(path.toStringFull());
            if (known == null) {
                TagConfigurationModel model = fetch(provider, path, false, false);
                JsonObject config = config(model);
                known = config == null ? new JsonObject()
                    : TagRouteHandler.merge(TagRouteHandler.inheritedJson(path, model), config);
                read.put(path.toStringFull(), known);
            }
            return known;
        }

        /** The named type, or the one a binding comes to with the instance's parameters; null when not known. */
        private static String dataType(JsonElement dataType, JsonObject parameters) {
            if (!(dataType instanceof JsonObject binding)) {
                return TagRouteHandler.isUnnamed(dataType) ? "Int4" : text(dataType);
            }
            String pattern = text(binding.get("binding"));
            if (pattern == null || parameters == null) {
                return null;
            }
            StringBuilder out = new StringBuilder();
            Matcher names = PARAMETER.matcher(pattern);
            while (names.find()) {
                // The platform keeps no text for one with another data type, or with none.
                if (!(ignoringCase(parameters, names.group(1)) instanceof JsonObject parameter)
                    || !"String".equalsIgnoreCase(text(parameter.get("dataType"))) || text(parameter.get("value")) == null) {
                    return null;
                }
                names.appendReplacement(out, Matcher.quoteReplacement(text(parameter.get("value"))));
            }
            String type = names.appendTail(out).toString();
            // The platform reads it whatever its case. Any other name is left to the comparison after the write.
            return TagRouteHandler.WHOLE_NUMBERS.keySet().stream().filter(type::equalsIgnoreCase).findFirst().orElse(null);
        }
    }
}
