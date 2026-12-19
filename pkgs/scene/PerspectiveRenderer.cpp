#include "PerspectiveRenderer.h"
#include "WallpaperEngine/Assets/AssetLocator.h"
#include "WallpaperEngine/Data/Model/Project.h"
#include "quickjs.h"
#include "WallpaperEngine/Data/Model/Property.h"
#include <cctype>
#include <cstdlib>
#include <string_view>
#include <functional>
#include <limits>
#include <glm/gtc/matrix_transform.hpp>
#include <glm/gtc/type_ptr.hpp>
#include <nlohmann/json.hpp>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <map>
#include <set>
#include <sstream>
#include <iostream>
#include <stdexcept>

extern float g_Time;
namespace WallpaperEngine::Render {
namespace {
using Json = nlohmann::json;
using Matrix = glm::mat4;
using Vec = glm::vec3;

void check(bool valid, const char* message) {
    if (!valid) throw std::runtime_error(message);
}

using Settings = std::map<std::string, Json>;

Settings properties(const Project& project) {
    Settings values;
    for (const auto& [key, property] : project.properties) {
        if (!property) continue;
        switch (property->getType()) {
        case DynamicValue::Boolean: values[key] = property->getBool(); break;
        case DynamicValue::Float: values[key] = property->getFloat(); break;
        case DynamicValue::Int: values[key] = property->getInt(); break;
        case DynamicValue::String: values[key] = property->getString(); break;
        case DynamicValue::Vec3: {
            auto v = property->getVec3();
            values[key] = {v.x, v.y, v.z};
            break;
        }
        default: break;
        }
    }
    return values;
}

Json unwrap(const Json& value, const Settings& settings) {
    if (!value.is_object()) return value;
    if (value.contains("user") && value.at("user").is_string()) {
        auto it = settings.find(value.at("user").get<std::string>());
        if (it != settings.end()) return it->second;
    }
    return value.contains("value") ? value.at("value") : Json();
}

float number(const Json& input, float fallback) {
    if (input.is_boolean()) return input.get<bool>() ? 1.f : 0.f;
    float result = fallback;
    if (input.is_number()) result = input.get<float>();
    if (input.is_string()) {
        std::istringstream stream(input.get<std::string>());
        if (!(stream >> result)) return fallback;
    }
    return std::isfinite(result) ? result : fallback;
}

Vec vec(const Json& v, Vec fallback) {
    if (v.is_number()) return Vec(number(v, fallback.x));
    if (v.is_array() && v.size() >= 3)
        return Vec(number(v[0],fallback.x),number(v[1],fallback.y),number(v[2],fallback.z));
    if (v.is_string()) {
        std::istringstream stream(v.get<std::string>());
        Vec result;
        if (stream >> result.x >> result.y >> result.z) return result;
    }
    return fallback;
}

struct Values {
    const Json& json;
    const Settings& settings;
    Json operator[](const char* key) const {
        return json.contains(key) ? unwrap(json.at(key), settings) : Json();
    }
    float scalar(const char* key, float fallback) const { return number((*this)[key],fallback); }
    Vec color(const char* key, Vec fallback) const { return vec((*this)[key],fallback); }
};

// MDLV mesh parts each have their own material, vertex and element buffers.
enum class Blend { Opaque, Alpha, Additive };
struct Material {
    Vec tint{1};
    float opacity=1, brightness=1, roughness=.8f, metallic=0;
    bool lit=true, depthTest=true, depthWrite=true;
    Blend blend=Blend::Opaque;
};

struct Mesh {
    GLuint vao{}, vertices{}, indices{}, texture{};
    GLsizei count{};
    GLenum indexType{};
    glm::vec2 uvScale{1};
    Material material;
    Vec center{};
    float radius{};
    ~Mesh() {
        glDeleteBuffers(1, &vertices);
        glDeleteBuffers(1, &indices);
        glDeleteVertexArrays(1, &vao);
    }
    void draw(GLint uvLocation) const {
        glUniform2fv(uvLocation, 1, glm::value_ptr(uvScale));
        glBindTexture(GL_TEXTURE_2D, texture);
        glBindVertexArray(vao);
        glDrawElements(GL_TRIANGLES, count, indexType, nullptr);
    }
};

uint32_t word(std::istream& stream) {
    unsigned char b[4];
    check(bool(stream.read(reinterpret_cast<char*>(b), 4)), "Truncated model header");
    return uint32_t(b[0]) | (uint32_t(b[1]) << 8) | (uint32_t(b[2]) << 16) | (uint32_t(b[3]) << 24);
}

void safePath(const std::string& path, const char* prefix) {
    check(path.starts_with(prefix) && path.find("..") == std::string::npos
          && path.find('\0') == std::string::npos && path.find('\\') == std::string::npos,
          "Invalid packaged asset path");
}

void readMaterial(Mesh& mesh, const AssetLocator& assets, const std::string& path,
                  RenderContext& context, const Settings& settings, GLuint white) {
    const auto pass = Json::parse(assets.readString(path)).at("passes").at(0);
    const auto constants = pass.value("constantshadervalues", Json::object());
    const Values shader{constants, settings};
    auto& mat = mesh.material;
    mat.tint = shader.color("color", shader.color("Color", Vec(1)));
    mat.brightness = std::clamp(shader.scalar("brightness",1),0.f,32.f);
    mat.opacity = std::clamp(shader.scalar("alpha",shader.scalar("Alpha",1)),0.f,1.f);
    mat.roughness = std::clamp(shader.scalar("roughness",.8f),.03f,1.f);
    mat.metallic = std::clamp(shader.scalar("metallic",0),0.f,1.f);
    const auto combos = pass.value("combos", Json::object());
    mat.lit = Values{combos,settings}.scalar("LIGHTING",1) != 0;
    const auto mode = pass.value("blending", "");
    if (mode == "additive") mat.blend = Blend::Additive;
    else if (mode == "translucent" || mode == "alpha" || mat.opacity < 1.f) mat.blend = Blend::Alpha;
    mat.depthTest = pass.value("depthtest","enabled") != "disabled";
    mat.depthWrite = pass.value("depthwrite","enabled") != "disabled";
    mesh.texture = white;
    const auto maps = pass.value("textures", Json::array());
    if (!maps.is_array() || maps.empty() || !maps.front().is_string()) return;
    auto texture = maps.front().get<std::string>();
    if (texture.empty() || texture == "None" || texture.starts_with("_rt_")) return;
    safePath(texture, "");
    check(texture.front() != '/', "Bad model texture");
    const auto image = context.resolveTexture(texture);
    mesh.texture = image->getTextureID(0);
    const glm::vec2 stored(image->getTextureWidth(0), image->getTextureHeight(0));
    check(stored.x > 0 && stored.y > 0, "Empty texture");
    mesh.uvScale = glm::vec2(image->getRealWidth(), image->getRealHeight()) / stored;
}

void readPart(std::istream& in, Mesh& mesh, const AssetLocator& assets, RenderContext& context,
              const Settings& settings, GLuint white) {
    char material[1024];
    check(bool(in.getline(material, sizeof(material), '\0')), "Bad model material");
    safePath(material, "materials/");
    readMaterial(mesh, assets, material, context, settings, white);
    const auto wide = word(in);
    check(wide <= 1, "Invalid model index type");
    float box[6];
    check(bool(in.read(reinterpret_cast<char*>(box), sizeof(box))), "Missing model bounds");
    for (float v : box) {
        check(std::isfinite(v), "Invalid model bounds");
    }
    const Vec low(box[0],box[1],box[2]), high(box[3],box[4],box[5]);
    mesh.center = (low + high) * .5f;
    mesh.radius = glm::length(high-low) * .5f;
    check(word(in) == 15, "Unsupported vertex layout");
    const auto bytes = word(in);
    constexpr uint32_t stride = sizeof(float) * 12;
    check(bytes && bytes % stride == 0 && bytes <= 192u*1024*1024, "Invalid vertex count");
    glGenVertexArrays(1, &mesh.vao);
    glBindVertexArray(mesh.vao);
    glGenBuffers(1, &mesh.vertices);
    glBindBuffer(GL_ARRAY_BUFFER, mesh.vertices);
    glBufferData(GL_ARRAY_BUFFER, bytes, nullptr, GL_STATIC_DRAW);
    // Stream the largest meshes in blocks, keeping peak RAM down.
    std::vector<char> buffer(1024*1024);
    for (uint32_t at = 0; at < bytes;) {
        const auto n = std::min<uint32_t>(bytes - at, buffer.size());
        check(bool(in.read(buffer.data(), n)), "Truncated vertex data");
        glBufferSubData(GL_ARRAY_BUFFER, at, n, buffer.data());
        at += n;
    }
    for (int i=0; i<3; ++i) {
        glEnableVertexAttribArray(i);
        const size_t offset = (i == 2 ? 10 : i*3) * sizeof(float);
        glVertexAttribPointer(i, i == 2 ? 2 : 3, GL_FLOAT, GL_FALSE, stride,
                              reinterpret_cast<void*>(offset));
    }
    const auto length = word(in);
    const uint32_t item = wide ? 4 : 2;
    check(length && length % (3*item) == 0 && length <= 64u*1024*1024, "Invalid index count");
    mesh.count = length / item;
    mesh.indexType = wide ? GL_UNSIGNED_INT : GL_UNSIGNED_SHORT;
    glGenBuffers(1, &mesh.indices);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, mesh.indices);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER, length, nullptr, GL_STATIC_DRAW);
    for (uint32_t at=0; at<length;) {
        const auto n = std::min<uint32_t>(length - at, buffer.size());
        check(bool(in.read(buffer.data(), n)), "Truncated model indices");
        for (size_t j=0; j<n; j+=item) {
            uint32_t index = 0;
            std::memcpy(&index, buffer.data()+j, item);
            check(index < bytes / stride, "Invalid model index");
        }
        glBufferSubData(GL_ELEMENT_ARRAY_BUFFER, at, n, buffer.data());
        at += n;
    }
    glBindVertexArray(0);
}

using Model = std::vector<std::unique_ptr<Mesh>>;

Model readModel(const AssetLocator& assets, RenderContext& context, const std::string& name,
                const Settings& settings, GLuint white) {
    safePath(name, "models/");
    auto input = assets.read(name);
    auto& in = *input;
    char tag[9];
    check(bool(in.read(tag, 9)), "Missing model header");
    const bool legacy = std::memcmp(tag, "MDLV0017", 9) == 0;
    check(legacy || std::memcmp(tag, "MDLV0023", 9) == 0, "Unsupported model version");
    check(word(in) == 15 && word(in) == 1, "Unsupported model layout");
    const auto parts = word(in);
    check(parts && parts <= (legacy ? 1u : 128u), "Invalid mesh count");
    Model result;
    for (uint32_t i=0; i<parts; ++i) {
        auto mesh = std::make_unique<Mesh>();
        readPart(in, *mesh, assets, context, settings, white);
        char tail[6]{};
        check(bool(in.read(tail, legacy ? 1 : sizeof(tail))) && std::all_of(tail,tail+6,[](char b){return b==0;}),
              "Unsupported model animation data");
        result.push_back(std::move(mesh));
    }
    return result;
}

// A textured image plane in model space (for example a luminous halo).
// Only single-pass colour textures use this path. Never treat a solid layer
// meant for a custom screen shader as a photograph.
Model readPlane(const AssetLocator& assets, RenderContext& context, const std::string& path,
                const Settings& settings, GLuint white) {
    safePath(path, "models/");
    const auto json=Json::parse(assets.readString(path));
    auto mesh=std::make_unique<Mesh>();
    const auto material=json.at("material").get<std::string>();
    safePath(material,"materials/");
    readMaterial(*mesh,assets,material,context,settings,white);
    if (mesh->texture==white) return {};
    mesh->material.lit=false;
    mesh->material.blend=Blend::Additive;
    mesh->material.depthWrite=false;
    mesh->radius=.707107f;
    const float vertices[][8]={
        {-.5f,-.5f,0, 0,0,1, 0,1}, { .5f,-.5f,0, 0,0,1, 1,1},
        { .5f, .5f,0, 0,0,1, 1,0}, {-.5f, .5f,0, 0,0,1, 0,0}};
    const uint16_t indices[]={0,1,2,2,3,0};
    glGenVertexArrays(1,&mesh->vao);
    glBindVertexArray(mesh->vao);
    glGenBuffers(1,&mesh->vertices);
    glBindBuffer(GL_ARRAY_BUFFER,mesh->vertices);
    glBufferData(GL_ARRAY_BUFFER,sizeof(vertices),vertices,GL_STATIC_DRAW);
    for (int i=0;i<3;i++) {
        glEnableVertexAttribArray(i);
        glVertexAttribPointer(i,i==2?2:3,GL_FLOAT,GL_FALSE,sizeof(vertices[0]),
                              reinterpret_cast<void*>(i*3*sizeof(float)));
    }
    glGenBuffers(1,&mesh->indices);
    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,mesh->indices);
    glBufferData(GL_ELEMENT_ARRAY_BUFFER,sizeof(indices),indices,GL_STATIC_DRAW);
    mesh->count=6;
    mesh->indexType=GL_UNSIGNED_SHORT;
    glBindVertexArray(0);
    Model result;
    result.push_back(std::move(mesh));
    return result;
}

// Each scene has its own QuickJS context and no access to the filesystem,
// processes, network, or Cinnamon. Bound both script execution and memory.
class Transforms {
    using Clock = std::chrono::steady_clock;
    Clock::time_point deadline;
    std::unique_ptr<JSRuntime, decltype(&JS_FreeRuntime)> runtime{JS_NewRuntime(), JS_FreeRuntime};
    std::unique_ptr<JSContext, decltype(&JS_FreeContext)> context{nullptr, JS_FreeContext};
    std::string evaluate(const std::string& code, int milliseconds) {
        auto ctx = context.get();
        deadline = Clock::now() + std::chrono::milliseconds(milliseconds);
        JSValue value = JS_Eval(ctx, code.c_str(), code.size(), "transforms", JS_EVAL_TYPE_GLOBAL);
        const bool error = JS_IsException(value);
        if (error) value = JS_GetException(ctx);
        size_t length = 0;
        const char* text = JS_ToCStringLen(ctx, &length, value);
        const auto output = text && length < 256*1024 ? std::string(text, length) : std::string();
        if (text) JS_FreeCString(ctx, text);
        JS_FreeValue(ctx, value);
        if (error) throw std::runtime_error("SceneScript: " + output.substr(0,200));
        return output;
    }
public:
    void init(const Json& objects, const Settings& settings, int width, int height) {
        check(bool(runtime), "Cannot create script runtime");
        JS_SetMemoryLimit(runtime.get(), 32*1024*1024);
        JS_SetMaxStackSize(runtime.get(), 1024*1024);
        JS_SetInterruptHandler(runtime.get(), [](JSRuntime*, void* p) -> int {
            return Clock::now() >= static_cast<Transforms*>(p)->deadline;
        }, this);
        context.reset(JS_NewContext(runtime.get()));
        check(bool(context), "Cannot create script context");
        static constexpr auto source =
#include "Transforms.inc"
        ;
        evaluate(std::string(source) + "\ninstall(" + objects.dump() + "," + Json(settings).dump() +
                 "," + std::to_string(width) + "," + std::to_string(height) + ")", 500);
    }
    Json tick(float seconds) {
        return Json::parse(evaluate("tick(" + std::to_string(seconds) + ")", 80));
    }
};

#include "ModelShaders.inc"

GLuint makeProgram(const char* vertex, const char* fragment) {
    GLuint program = glCreateProgram();
    for (auto type : {GL_VERTEX_SHADER, GL_FRAGMENT_SHADER}) {
        const char* source = type == GL_VERTEX_SHADER ? vertex : fragment;
        GLuint shader = glCreateShader(type);
        glShaderSource(shader, 1, &source, nullptr);
        glCompileShader(shader);
        GLint ok;
        glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
        if (!ok) {
            char log[1024]{};
            glGetShaderInfoLog(shader, sizeof(log), nullptr, log);
            throw std::runtime_error(log);
        }
        glAttachShader(program, shader);
        glDeleteShader(shader);
    }
    glLinkProgram(program);
    GLint ok;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    check(ok, "Cannot link model shaders");
    return program;
}

// Controllers on image layers can drive the models through shared fields.
// Match only assignments consumed by transforms, leaving HUD scripts dormant.
std::set<std::string> sharedFields(const Json& property, bool writes=false) {
    std::set<std::string> fields;
    if (!property.contains("script") || !property["script"].is_string()) return fields;
    const auto& text=property["script"].get_ref<const std::string&>();
    for (size_t pos=0; (pos=text.find("shared.",pos))!=std::string::npos;) {
        const auto start=pos+=7;
        while (pos<text.size() && (std::isalnum(static_cast<unsigned char>(text[pos]))
               || text[pos]=='_' || text[pos]=='$')) ++pos;
        if (pos==start) continue;
        if (writes) {
            const auto op=text.find_first_not_of(" \t\n\r",pos);
            if (op==std::string::npos || text[op]!='=' || text.compare(op,2,"==")==0) continue;
        }
        fields.insert(text.substr(start,pos-start));
    }
    return fields;
}

struct Layer {
    int id, parent;
    Vec dimensions{1};
    const Model* model=nullptr;
    Matrix world{1};
    Vec tint{1};
    float alpha=1, brightness=1, fov=0;
    bool visible=true, casts=true;
    enum Light { NoneLight, Directional, Point } light=NoneLight;
    float intensity=1, radius=1;
};

struct Draw {
    const Layer* layer;
    const Mesh* mesh;
    Vec center;
    float radius, distance;
    bool transparent;
};

struct Bounds {
    Vec low{std::numeric_limits<float>::max()}, high{-std::numeric_limits<float>::max()};
    bool valid=false;
    void add(const Draw& draw) {
        low=glm::min(low,draw.center-Vec(draw.radius));
        high=glm::max(high,draw.center+Vec(draw.radius));
        valid=true;
    }
    Vec center() const { return (low+high)*.5f; }
    float radius() const { return std::max(.001f,glm::length(high-low)*.5f); }
};

struct LightSource {
    Vec position, energy;
    float range;
};

Matrix look(Vec position,Vec direction,Vec up) {
    if (glm::length(direction)<1e-6f) direction=Vec(0,0,-1);
    direction=glm::normalize(direction);
    if (glm::length(glm::cross(direction,up))<1e-5f)
        up=std::abs(direction.y)<.9f ? Vec(0,1,0) : Vec(0,0,1);
    return glm::lookAt(position, position+direction, up);
}

class PerspectiveRenderer final : public CWallpaper {
    static constexpr int shadowSize=1024;
    int width, height;
    GLuint program{}, depth{}, white{}, shadowProgram{}, shadowFbo{}, shadowMap{};
    float start=-1, fov=50, nearClip=.01f, farClip=10000, zoom=1;
    Vec eye{0}, target{0,0,-1}, up{0,1,0}, ambient{}, sky{}, clear{};
    bool autoFrame=false, ortho=false, allowFraming=false;
    const Layer* focus=nullptr;
    const Mesh* focusMesh=nullptr;
    glm::vec2 canvas{};
    int activeCamera=-1, scriptWarnings=0;
    std::vector<Layer> layers;
    std::vector<int> order;
    std::map<std::string, Model> models;
    Transforms transforms;
    std::vector<Draw> draws;
    std::vector<LightSource> lights;
    Matrix camera{1}, shadowCamera{1};
    GLuint active{};
    GLint uniform(const char* key) const { return glGetUniformLocation(active,key); }
    void matrix(const char* key,const Matrix& m) const {
        glUniformMatrix4fv(uniform(key),1,GL_FALSE,glm::value_ptr(m));
    }
    void vector(const char* key,Vec v) const { glUniform3fv(uniform(key),1,glm::value_ptr(v)); }
    void use(GLuint shader,const Matrix& viewProjection) {
        active=shader;
        glUseProgram(shader);
        glActiveTexture(GL_TEXTURE0);
        glUniform1i(uniform("albedo"),0);
        matrix("camera",viewProjection);
    }

    // Resolve parent indices once. Keep the original layer order for scripts.
    void buildOrder() {
        std::map<int,int> indices;
        for (size_t i=0;i<layers.size();i++) indices.emplace(layers[i].id,int(i));
        std::vector<int> marked(layers.size());
        std::function<void(int,int)> visit=[&](int i,int depth) {
            if (marked[i]==2) return;
            check(!marked[i] && depth<256,"Cyclic or too deep model hierarchy");
            marked[i]=1;
            auto& parent=layers[i].parent;
            auto node=indices.find(parent);
            parent=(parent<0 || node==indices.end()) ? -1 : node->second;
            if (parent>=0) visit(parent,depth+1);
            marked[i]=2;
            order.push_back(i);
        };
        for (size_t i=0;i<layers.size();i++) visit(int(i),0);
    }

    void load(const Json& scene) {
        const auto& raw=scene.at("objects");
        check(raw.is_array() && raw.size()<=2048,"Unexpected scene object count");
        const auto settings=properties(getWallpaperData().project);
        const auto general=scene.value("general",Json::object());
        const Values params{general,settings};
        ambient=params.color("ambientcolor",Vec(.035f));
        sky=params.color("skylightcolor",Vec(0));
        clear=params.color("clearcolor",Vec(0));
        fov=params.scalar("fov",50);
        nearClip=params.scalar("nearz",.01f);
        farClip=params.scalar("farz",10000);
        zoom=params.scalar("zoom",1);
        if (nearClip<=0) nearClip=.01f;
        check(farClip>nearClip && zoom>0 && fov>0 && fov<179,"Invalid camera settings");
        const auto projection=general.value("orthogonalprojection",Json());
        if (projection.is_object()) {
            const Values dimensions{projection,settings};
            canvas={dimensions.scalar("width",width),dimensions.scalar("height",height)};
            ortho=canvas.x>0 && canvas.y>0;
        }
        const auto view=scene.value("camera",Json::object());
        const Values defaults{view,settings};
        eye=defaults.color("eye",Vec(0));
        target=defaults.color("center",Vec(0,0,-1));
        up=defaults.color("up",Vec(0,1,0));
        autoFrame=!view.contains("eye") || glm::length(target-eye)<1e-6f;

        std::map<int,const Json*> lookup;
        std::set<int> needed;
        for (const auto& o:raw) {
            const int id=o.at("id");
            check(lookup.emplace(id,&o).second,"Duplicate model layer ID");
        }
        std::set<int> planes;
        for (const auto& o:raw) {
            // Animated, textured billboards attached to a scene root. Do not
            // pull in hidden texture sources or click targets from the HUD.
            const int parent=o.value("parent",-1);
            if (o.contains("image") && o.at("image").is_string() && o.contains("size")
                && lookup.contains(parent) && !lookup.at(parent)->contains("parent")
                && o.contains("scale") && o.at("scale").contains("script")
                && o.contains("origin") && o.at("origin").contains("script")
                && !o.at("image").get_ref<const std::string&>().starts_with("models/util/"))
                planes.insert(o.at("id").get<int>());
            if (!planes.contains(o.at("id").get<int>()) && !o.contains("model") && !o.contains("light") && !o.contains("camera")) continue;
            int id=o.at("id");
            while (lookup.contains(id) && needed.insert(id).second)
                id=lookup.at(id)->value("parent",-1);
        }
        std::set<std::string> fields;
        for (const int id:needed) {
            const auto& node=*lookup.at(id);
            for (const auto* key:{"origin","angles","scale","fov"}) {
                if (node.contains(key)) fields.merge(sharedFields(node.at(key)));
            }
        }
        // Numeric per-layer preferences are supplied by the user's profile.
        // Never change a project's files or accept new script source here.
        Json preferences=Json::object();
        if (const auto* local=std::getenv("IZMAYLOVO_SCENE_VALUES")) {
            auto values=Json::parse(local,nullptr,false);
            if (values.is_object()) preferences=std::move(values);
        }
        Json scripts=Json::array();
        size_t instances=0;
        for (const auto& o:raw) {
            const int id=o.at("id");
            const bool controller=!o.contains("parent") && o.contains("visible")
                && o.at("visible").contains("script") && !o.contains("image")
                && !o.contains("particle") && !o.contains("text") && !o.contains("sound");
            const bool indirect=!needed.contains(id) && !controller;
            if (indirect) {
                if (!o.contains("visible")) continue;
                const auto writers=sharedFields(o.at("visible"),true);
                if (std::none_of(writers.begin(),writers.end(),[&](const auto& k){return fields.contains(k);}))
                    continue;
            }
            Json props=Json::object();
            const auto overrides=preferences.find(std::to_string(id));
            for (auto key:{"id","name","parent","origin","angles","scale","visible","alpha","brightness","fov"}) {
                const std::string_view field(key);
                if (!o.contains(key)) continue;
                if (indirect && field!="visible" && field!="name" && field!="id") continue;
                auto& spec=props[key]=o.at(key);
                if (!spec.contains("scriptproperties") || overrides==preferences.end() ||
                    !overrides->contains(key) || !overrides->at(key).is_object()) continue;
                auto& params=spec["scriptproperties"];
                for (const auto& [name,value]:overrides->at(key).items()) {
                    if (value.is_number() && params.contains(name) && params[name].is_number())
                        params[name]=value;
                }
            }
            scripts.push_back(std::move(props));

            Layer layer{id,o.value("parent",-1)};
            const Values data{o,settings};
            layer.casts=data.scalar("castshadow",1)!=0;
            layer.tint=data.color("color",Vec(1));
            if (o.contains("camera") && o.at("camera").is_string() &&
                (activeCamera<0 || o.at("camera")=="default")) {
                activeCamera=int(layers.size());
                allowFraming=!o.contains("angles") && !o.contains("parent");
                zoom=std::max(.01f,data.scalar("zoom",zoom));
            }
            if (o.contains("light")) {
                const auto type=data["light"];
                if (type=="ldirectional" || type=="directional") layer.light=Layer::Directional;
                if (type=="lpoint" || type=="point") layer.light=Layer::Point;
                layer.radius=std::max(.001f,data.scalar("radius",100));
                layer.intensity=std::max(0.f,data.scalar("intensity",1));
            }
            const bool plane=planes.contains(id);
            const auto model=data[plane?"image":"model"];
            if (model.is_string()) {
                auto path=model.get<std::string>();
                std::replace(path.begin(),path.end(),'\\','/');
                if (path.size()>4 && path!="None") {
                    auto [it,fresh]=models.try_emplace(path);
                    if (fresh) {
                        try {
                            it->second=plane
                                ? readPlane(getAssetLocator(),getContext(),path,settings,white)
                                : readModel(getAssetLocator(),getContext(),path,settings,white);
                        } catch (const std::exception& e) {
                            std::clog<<"Skipped model "<<path<<": "<<e.what()<<'\n';
                        }
                    }
                    if (!it->second.empty()) {
                        if (plane) {
                            std::istringstream dims(data["size"].get<std::string>());
                            if (dims>>layer.dimensions.x>>layer.dimensions.y) layer.model=&it->second;
                            layer.casts=false;
                        } else {
                            layer.model=&it->second;
                            ++instances;
                        }
                    }
                }
            }
            layers.push_back(layer);
        }
        check(instances>0,"No compatible meshes found in model scene");
        buildOrder();
        std::clog<<"3D scene: "<<instances<<" model instances, "<<layers.size()<<" layers"<<std::endl;
        transforms.init(scripts,settings,width,height);
    }

    void update(float seconds) {
        const auto result=transforms.tick(seconds);
        const auto& state=result.at("layers");
        check(state.is_array() && state.size()==layers.size(),"Invalid transform data");
        const int skipped=result.at("skipped");
        if (skipped!=scriptWarnings) {
            std::clog<<"Model script warnings: "<<skipped<<std::endl;
            scriptWarnings=skipped;
        }
        draws.clear();
        lights.clear();
        for (int i:order) {
            const auto& v=state.at(i);
            check(v.is_array() && v.size()==13,"Invalid model transform");
            auto triple=[&](int j) {
                Vec out;
                for (int k=0;k<3;++k) {
                    out[k]=v.at(j+k).get<float>();
                    check(std::isfinite(out[k]),"Non-finite model transform");
                }
                return out;
            };
            auto& layer=layers[i];
            Matrix m=layer.parent<0 ? Matrix(1) : layers[layer.parent].world;
            m=glm::translate(m,triple(0));
            const Vec angles=glm::radians(triple(3));
            m=glm::rotate(m,angles.z,Vec(0,0,1));
            m=glm::rotate(m,angles.y,Vec(0,1,0));
            m=glm::rotate(m,angles.x,Vec(1,0,0));
            layer.world=glm::scale(m,triple(6)*layer.dimensions);
            layer.visible=v.at(9).get<bool>() && (layer.parent<0 || layers[layer.parent].visible);
            layer.alpha=std::clamp(number(v[10],1),0.f,1.f);
            layer.brightness=std::clamp(number(v[11],1),0.f,32.f);
            layer.fov=number(v[12],0);
            if (!layer.visible) continue;
            if (layer.light!=Layer::NoneLight && lights.size()<8) {
                const Vec power=layer.tint*layer.intensity*layer.brightness;
                if (layer.light==Layer::Directional) {
                    const Vec dir=-Vec(m[0]);
                    if (glm::length(dir)>1e-6f)
                        lights.insert(lights.begin(),{glm::normalize(dir),power*.55f,0});
                } else lights.push_back({Vec(m[3]),power,layer.radius});
            }
            if (!layer.model || layer.alpha<=0) continue;
            const auto& world=layer.world;
            if (std::abs(glm::determinant(glm::mat3(world)))<1e-15f) continue;
            const float scale=std::max({glm::length(Vec(world[0])),glm::length(Vec(world[1])),
                                        glm::length(Vec(world[2]))});
            for (const auto& mesh:*layer.model) {
                if (mesh->material.opacity<=0) continue;
                draws.push_back({&layer,mesh.get(),Vec(world*glm::vec4(mesh->center,1)),
                    mesh->radius*scale,0,mesh->material.blend!=Blend::Opaque || layer.alpha<1});
            }
        }
        if (lights.empty()) lights.push_back({glm::normalize(Vec(-.5,.75,1)),Vec(1),0});
    }

    // Some projects supply only a camera position and animate the subject
    // from outside the frame. Pick a subject once, never jump between objects.
    // Preserve authored rotations, and leave ordinary in-frame shots alone.
    Vec framedDirection(const Layer& cameraLayer, float angle, float aspect) {
        const Vec forward=-Vec(cameraLayer.world[2]);
        if (!allowFraming || glm::length(forward)<1e-6f) return forward;
        const Vec axis=glm::normalize(forward);
        const float slope=std::tan(glm::radians(angle)*.5f)/zoom;
        if (!focus && !draws.empty()) {
            float largest=0;
            allowFraming=false;
            for (const auto& d:draws) {
                if (!d.mesh->material.lit || d.transparent) continue;
                const Vec offset=d.center-eye;
                const float depth=glm::dot(offset,axis);
                if (depth<=0) continue;
                const float weight=d.radius/glm::length(offset);
                if (weight>largest) {
                    largest=weight;
                    focus=d.layer;
                    focusMesh=d.mesh;
                }
            }
            if (largest<.25f) return forward;
            const Vec offset=Vec(focus->world*glm::vec4(focusMesh->center,1))-eye;
            const float edge=glm::dot(offset,axis)*slope;
            allowFraming=std::abs(offset.y)>edge || std::abs(offset.x)>edge*aspect;
        }
        if (!allowFraming || !focus || !focus->visible) return forward;
        const Vec offset=Vec(focus->world*glm::vec4(focusMesh->center,1))-eye;
        const float depth=glm::dot(offset,axis);
        if (depth<=0) return forward;
        const Vec lateral=offset-axis*depth;
        const float radius=focusMesh->radius*glm::length(Vec(focus->world[0]));
        return axis*std::max(depth,1.3f*radius)+lateral;
    }

    void prepareCamera() {
        const float aspect=float(width)/height;
        if (ortho) {
            // Orthographic model layers use the same canvas coordinates as images.
            const float size=std::min(canvas.y,canvas.x/aspect)*.5f/zoom;
            eye=Vec(canvas*.5f,farClip*.5f);
            camera=glm::ortho(-size*aspect,size*aspect,-size,size,0.f,farClip);
            camera[1][1]*=-1;
            camera=glm::translate(camera,-eye);
        } else {
            Matrix view;
            float angle=fov;
            if (activeCamera>=0) {
                const auto& layer=layers[activeCamera];
                if (layer.fov>0 && layer.fov<179) angle=layer.fov;
                eye=Vec(layer.world[3]);
                view=look(eye,framedDirection(layer,angle,aspect),Vec(layer.world[1]));
            } else {
                if (autoFrame) {
                    Bounds bounds;
                    for (const auto& d:draws) if (d.mesh->material.lit) bounds.add(d);
                    if (!bounds.valid) for (const auto& d:draws) bounds.add(d);
                    if (bounds.valid) {
                        target=bounds.center();
                        const float slope=std::tan(glm::radians(angle)*.5f)*std::min(aspect,1.f)/zoom;
                        eye=target+Vec(0,0,bounds.radius()/std::sin(std::atan(slope)));
                    }
                }
                view=look(eye,target-eye,up);
            }
            camera=glm::perspective(glm::radians(angle),aspect,nearClip,farClip);
            camera[0][0]*=zoom;
            camera[1][1]*=-zoom;
            camera*=view;
        }
        for (auto& draw:draws) draw.distance=glm::distance(eye,draw.center)+draw.radius;
        std::stable_sort(draws.begin(),draws.end(),[](const Draw& a,const Draw& b) {
            if (a.transparent!=b.transparent) return !a.transparent;
            return a.transparent && a.distance>b.distance;
        });
    }

    void setupShadow() {
        glGenFramebuffers(1,&shadowFbo);
        glBindFramebuffer(GL_FRAMEBUFFER,shadowFbo);
        glGenTextures(1,&shadowMap);
        glBindTexture(GL_TEXTURE_2D,shadowMap);
        glTexImage2D(GL_TEXTURE_2D,0,GL_DEPTH_COMPONENT24,shadowSize,shadowSize,0,
                     GL_DEPTH_COMPONENT,GL_UNSIGNED_INT,nullptr);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_COMPARE_MODE,GL_COMPARE_REF_TO_TEXTURE);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_COMPARE_FUNC,GL_LEQUAL);
        glFramebufferTexture2D(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,GL_TEXTURE_2D,shadowMap,0);
        glDrawBuffer(GL_NONE);
        glReadBuffer(GL_NONE);
        check(glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE,"Missing shadow depth buffer");
    }

    // Fit a directional shadow map to the visible geometry. Tiny, distant
    // models and unlit backdrops should not consume its depth precision.
    bool shadows() {
        if (lights.front().range>0) return false;
        Bounds bounds;
        for (const auto& d:draws) {
            if (!d.layer->casts || !d.mesh->material.lit || d.radius < .005f*d.distance) continue;
            bounds.add(d);
        }
        if (!bounds.valid) return false;
        const Vec dir=lights.front().position;
        const float r=bounds.radius();
        const Vec pos=bounds.center()+dir*(2*r);
        shadowCamera=glm::ortho(-r,r,-r,r,0.f,4*r)*look(pos,-dir,Vec(0,1,0));
        glBindFramebuffer(GL_FRAMEBUFFER,shadowFbo);
        glViewport(0,0,shadowSize,shadowSize);
        glClear(GL_DEPTH_BUFFER_BIT);
        // The 3x3 PCF footprint reaches adjacent texels. Bias by the depth
        // slope of each caster so a curved surface cannot stripe itself.
        glEnable(GL_POLYGON_OFFSET_FILL);
        glPolygonOffset(2.25f, 4.f);
        use(shadowProgram,shadowCamera);
        const auto uv=uniform("uvScale");
        for (const auto& d:draws) {
            if (!d.layer->casts || !d.mesh->material.lit || d.mesh->material.blend==Blend::Additive) continue;
            matrix("model",d.layer->world);
            glUniform1f(uniform("opacity"),d.layer->alpha*d.mesh->material.opacity);
            d.mesh->draw(uv);
        }
        glDisable(GL_POLYGON_OFFSET_FILL);
        return true;
    }

    void renderFrame(const glm::ivec4&) override {
        if (start<0) start=g_Time;
        update(g_Time-start);
        prepareCamera();
        glDepthMask(GL_TRUE);
        glDisable(GL_CULL_FACE);
        glDisable(GL_BLEND);
        glEnable(GL_DEPTH_TEST);
        glDepthFunc(GL_LEQUAL);
        const bool hasShadow=shadows();
        glBindFramebuffer(GL_FRAMEBUFFER,getWallpaperFramebuffer());
        glViewport(0,0,width,height);
        glClearColor(clear.r,clear.g,clear.b,1);
        glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
        use(program,camera);
        vector("eye",eye);
        vector("ambient",glm::max(ambient,Vec(.008f)));
        vector("skyLight",sky);
        glUniform1i(uniform("hasShadow"),hasShadow);
        matrix("shadowCamera",shadowCamera);
        glActiveTexture(GL_TEXTURE1);
        glBindTexture(GL_TEXTURE_2D,shadowMap);
        glUniform1i(uniform("shadowMap"),1);
        glActiveTexture(GL_TEXTURE0);
        glUniform1i(uniform("lightCount"),GLint(lights.size()));
        for (size_t i=0;i<lights.size();++i) {
            const auto idx="["+std::to_string(i)+"]";
            const auto& light=lights[i];
            const Vec p=light.position;
            glUniform4f(uniform(("lights"+idx).c_str()),p.x,p.y,p.z,light.range);
            vector(("energy"+idx).c_str(),light.energy);
        }
        const auto uv=uniform("uvScale");
        for (const auto& d:draws) {
            const auto& mat=d.mesh->material;
            if (d.transparent) {
                glEnable(GL_BLEND);
                glBlendFuncSeparate(GL_SRC_ALPHA,mat.blend==Blend::Additive ? GL_ONE : GL_ONE_MINUS_SRC_ALPHA,
                                    GL_ONE,GL_ONE_MINUS_SRC_ALPHA);
            }
            if (mat.depthTest) glEnable(GL_DEPTH_TEST);
            else glDisable(GL_DEPTH_TEST);
            glDepthMask(mat.depthWrite && mat.blend!=Blend::Additive);
            matrix("model",d.layer->world);
            const auto normal=glm::transpose(glm::inverse(glm::mat3(d.layer->world)));
            glUniformMatrix3fv(uniform("normalMatrix"),1,GL_FALSE,glm::value_ptr(normal));
            vector("tint",mat.tint*d.layer->tint*mat.brightness*d.layer->brightness);
            glUniform1f(uniform("opacity"),d.layer->alpha*mat.opacity);
            glUniform1f(uniform("roughness"),mat.roughness);
            glUniform1f(uniform("metallic"),mat.metallic);
            glUniform1i(uniform("lit"),mat.lit);
            glUniform1i(uniform("translucent"),d.transparent);
            d.mesh->draw(uv);
        }
        glDepthMask(GL_TRUE);
        glDisable(GL_BLEND);
        glBindVertexArray(0);
    }
public:
    PerspectiveRenderer(const Wallpaper& w, RenderContext& context, AudioContext& audio,
                        const WallpaperState::TextureUVsScaling& scaling, const uint32_t& clamp)
        : CWallpaper(w,context,audio,scaling,clamp),
          width(context.getOutput().getFullWidth()), height(context.getOutput().getFullHeight()) {
        check(width>0 && height>0, "Missing output dimensions");
        setupFramebuffers();
        glBindFramebuffer(GL_FRAMEBUFFER, getWallpaperFramebuffer());
        glGenRenderbuffers(1, &depth);
        glBindRenderbuffer(GL_RENDERBUFFER, depth);
        glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH_COMPONENT24, width, height);
        glFramebufferRenderbuffer(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,GL_RENDERBUFFER,depth);
        check(glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE, "Missing depth buffer");
        setupShadow();
        glGenTextures(1,&white);
        glBindTexture(GL_TEXTURE_2D,white);
        const uint32_t pixel=0xffffffff;
        glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,1,1,0,GL_RGBA,GL_UNSIGNED_BYTE,&pixel);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
        program=makeProgram(modelVertex,modelFragment);
        shadowProgram=makeProgram(modelVertex,shadowFragment);
        load(Json::parse(getAssetLocator().readString(w.filename)));
    }
    ~PerspectiveRenderer() override {
        glDeleteTextures(1,&white);
        glDeleteTextures(1,&shadowMap);
        glDeleteFramebuffers(1,&shadowFbo);
        glDeleteRenderbuffers(1,&depth);
        glDeleteProgram(shadowProgram);
        glDeleteProgram(program);
    }
    int getWidth() const override { return width; }
    int getHeight() const override { return height; }
};
}

std::unique_ptr<CWallpaper> makePerspectiveRenderer(const Wallpaper& w, RenderContext& context,
    AudioContext& audio, const WallpaperState::TextureUVsScaling& scaling, const uint32_t& clamp) {
    return std::make_unique<PerspectiveRenderer>(w,context,audio,scaling,clamp);
}
}
