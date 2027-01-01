package com.gaskony.scriptide.gateway.routes;

import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.byName;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.children;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.nameIn;
import static com.gaskony.scriptide.gateway.routes.TagRouteHandler.named;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.inductiveautomation.ignition.common.tags.config.CollisionPolicy;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.model.TagProvider;

import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * The values that members of UDT instances have from their definition. When such a member gets another data type, its
 * own, its definition's or a parameter's, the platform converts the value and makes it the instance's own: 70000 is 0
 * for an Int2, and stays 0 when the type goes back. {@link OwnValues} does the same for those that were its own before.
 */
final class Inherited {

    private final TagProvider provider;
    private final Before definitions;
    private final Map<String, JsonElement> values = new LinkedHashMap<>();
    /** What the write gives the definitions' members for a value, by {@code type/member} in lower case. */
    private final Map<String, JsonElement> given = new HashMap<>();
    private Readings types;

    Inherited(TagProvider provider, Before definitions) {
        this.provider = provider;
        this.definitions = definitions;
    }

    /** The member's value from its definition, for a save that gives it a data type and no value; else {@code null}. */
    static JsonElement beside(TagProvider provider, TagPath path, JsonObject edited) throws Exception {
        if (edited.has("value") || !edited.has("dataType")) {
            return null;
        }
        JsonObject has = TagRouteHandler.inheritedJson(path, TagRouteHandler.fetch(provider, path, false, false));
        JsonElement value = has.get("value");
        return value == null || value.isJsonNull() || !ValueTypes.usesValue(edited.has("valueSource") ? edited : has) ? null : value;
    }

    /** What is wrong with that value for the new type; {@code null} when nothing is, or the type is the one it had. */
    static String problem(JsonElement value, JsonObject current, JsonObject edited) {
        if (value == null || !(edited.get("dataType") instanceof JsonPrimitive type) || type.equals(current.get("dataType"))
            || OwnValues.holds(type.getAsString(), value)) {
            return null;
        }
        JsonObject tag = new JsonObject();
        tag.add("dataType", type);
        tag.add("value", value);
        String problem = TagRouteHandler.rangeProblem(tag);
        return problem == null ? null : "The value that it has from its UDT definition does not fit the new data type: " + problem;
    }

    /** Take out of what is {@code stored} what the platform made of this save itself, so that it is not taken for somebody else's. */
    static void leaveOutOurs(JsonObject written, JsonObject stored, JsonElement beside) {
        JsonElement value = stored.get("value");
        if (value != null && !written.has("value") && (value.isJsonNull() || beside != null && OwnValues.isSame(beside, value))) {
            // For a tag that gets another data type: none, or for a member its definition's.
            stored.remove("value");
        } else if (NewTags.isTable(value) && written.get("value") instanceof JsonPrimitive text && text.isString()
            && HandlerSupport.sameJson(NewTags.parsed(text.getAsString().isEmpty() ? NO_TABLE : text.getAsString()), NewTags.parsed(value.getAsString()))) {
            // A member's table is text in the document, which need not be spelled as the platform spells it.
            stored.add("value", text);
        }
    }

    private static final String NO_TABLE = "{\"columns\":[],\"rows\":[]}";

    /** For a save: {@code root} is the whole provider when it changes a definition's data types, {@code beside} what {@link #beside} gave. */
    static Inherited beforeSave(TagProvider provider, TagPath path, JsonObject root, JsonObject existing, JsonObject edited, JsonElement beside,
                                Set<String> retyped) throws Exception {
        Inherited out = new Inherited(provider, new Before(provider, path.getSource(), CollisionPolicy.Overwrite));
        if (root != null) {
            JsonObject own = edited.deepCopy();
            own.remove("tags");
            out.addGiven(own, path.toStringPartial());
            for (JsonObject each : children(root)) {
                out.addAll(each, "[" + path.getSource() + "]" + nameIn(each), retyped);
            }
        } else if (beside != null) {
            out.values.put(path.toStringFull(), beside);
        } else if (existing != null && retyped == null) {
            out.addWritten(edited, existing, path.toStringFull(), true);
        }
        return out.read();
    }

    /** A definition, or a member of one, that is about to be written: what it gives a value is not lost. {@code path}: without the provider. */
    void addGiven(JsonObject typed, String path) {
        JsonObject tag = named(typed);
        if (tag.has("value")) {
            given.put(path.toLowerCase(Locale.ROOT).replaceFirst("^" + NewTags.TYPES + "/", ""), tag.get("value"));
        }
        children(tag).stream().filter(each -> nameIn(named(each)) != null).forEach(each -> addGiven(each, path + "/" + nameIn(named(each))));
    }

    /** Every instance in this tag whose member of one of these names, {@code null} for all, has its value and data type from the definition. */
    void addAll(JsonObject tag, String path, Set<String> names) throws Exception {
        if ("UdtInstance".equals(NewTags.text(tag.get("tagType")))) {
            for (var member : definitions.members(NewTags.text(tag.get("typeId"))).entrySet()) {
                String name = member.getKey().substring(member.getKey().lastIndexOf('/') + 1);
                JsonObject own = names == null || names.contains(name) ? at(tag, member.getKey()) : null;
                if ((names == null || names.contains(name)) && (own == null || !own.has("value") && !own.has("dataType"))) {
                    put(path, member.getValue());
                }
            }
        } else if (!"UdtType".equals(NewTags.text(tag.get("tagType")))) {
            for (JsonObject child : children(tag)) {
                addAll(child, path + "/" + nameIn(child), names);
            }
        }
    }

    /** The members of this instance that the document gives a data type of their own, or another one by a parameter, and no value. */
    void addWritten(JsonObject typed, JsonObject before, String path, boolean merges) throws Exception {
        JsonObject tag = named(typed);
        if (!"UdtInstance".equals(NewTags.text(before.get("tagType"))) || !tag.has("parameters") && !namesTypes(tag)) {
            return;
        }
        for (var member : definitions.members(NewTags.text(before.get("typeId"))).entrySet()) {
            JsonObject sent = at(tag, member.getKey());
            JsonObject own = at(before, member.getKey());
            boolean isTyped = sent != null && sent.has("dataType") || tag.has("parameters") && member.getValue().get("dataType") instanceof JsonObject;
            if (isTyped && (sent == null || !sent.has("value")) && !(merges && own != null && own.has("value"))) {
                put(path, member.getValue());
            }
        }
    }

    /** Paths that the write gives a value. */
    void leaveOut(Set<String> paths) {
        Set<String> out = new HashSet<>();
        paths.forEach(path -> out.add(path.toLowerCase(Locale.ROOT)));
        values.keySet().removeIf(path -> out.contains(path.toLowerCase(Locale.ROOT)));
    }

    private static boolean namesTypes(JsonObject typed) {
        return children(typed).stream().map(TagRouteHandler::named).anyMatch(each -> each.has("dataType") || namesTypes(each));
    }

    /** The tag in this one at that path, {@code null} for none. */
    private static JsonObject at(JsonObject tag, String path) {
        JsonObject at = tag;
        for (String name : path.split("/")) {
            at = at == null ? null : byName(at).get(name);
        }
        return at == null ? null : named(at);
    }

    private void put(String instance, JsonObject member) {
        JsonElement value = member.get("value");
        JsonElement next = given.get(NewTags.text(member.get(Before.VALUE_FROM)));
        // Another one is somebody's own doing; the same one is lost as if it had not been given.
        if (value != null && !value.isJsonNull() && ValueTypes.usesValue(member) && (next == null || OwnValues.isSame(value, next))) {
            values.put(instance + "/" + NewTags.text(member.get(Before.PATH)), value);
        }
    }

    /** To be called before the write: the data types that they have until then. */
    Inherited read() throws Exception {
        types = Readings.of(provider, values.keySet().stream().map(path -> path + ".DataType").toList());
        return this;
    }

    /** One sentence for each that its new data type does not hold, as {@link OwnValues#changed}. */
    List<String> lost(long since) throws Exception {
        if (types == null || values.isEmpty()) {
            return List.of();
        }
        Readings now = Readings.of(provider, values.keySet().stream().map(path -> path + ".DataType").toList());
        values.keySet().removeIf(path -> now.text(path + ".DataType") == null || now.text(path + ".DataType").equals(types.text(path + ".DataType")));
        return OwnValues.changed(provider, values, null, since, null, "from its UDT definition");
    }
}
