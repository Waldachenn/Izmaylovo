# Build only the scene renderer from the pinned linux-wallpaperengine tree.
cmake_minimum_required(VERSION 3.20)
project(izmaylovo-scene LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_MODULE_PATH "${PROJECT_SOURCE_DIR}/CMakeModules")
find_package(X11 REQUIRED)
find_package(OpenGL REQUIRED)
find_package(GLEW REQUIRED)
find_package(DBus REQUIRED)
find_package(SDL2 REQUIRED)
find_package(LZ4 REQUIRED)
find_package(FFMPEG REQUIRED)
find_package(PulseAudio REQUIRED)
find_package(Freetype REQUIRED)
find_package(glfw3 3.4 REQUIRED)

set(BUILD_SHARED_LIBS OFF)
set(ENABLE_OPT OFF)
set(ENABLE_GLSLANG_BINARIES OFF CACHE BOOL "" FORCE)
set(GLSLANG_TESTS OFF CACHE BOOL "" FORCE)
set(SPIRV_CROSS_CLI OFF CACHE BOOL "" FORCE)
set(KISSFFT_TEST OFF)
set(KISSFFT_TOOLS OFF)
set(QJS_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
foreach(dep IN ITEMS glslang-WallpaperEngine SPIRV-Cross-WallpaperEngine kissfft argparse quickjs)
    add_subdirectory(src/External/${dep} ${dep} EXCLUDE_FROM_ALL)
endforeach()
set(js "${PROJECT_SOURCE_DIR}/src/WallpaperEngine/Scripting/resources")
file(READ "${js}/builtins.js" WPENGINE_SCRIPT_BUILTINS)
configure_file("${js}/Builtins.generated.h.in"
    "${PROJECT_BINARY_DIR}/WallpaperEngine/Scripting/Builtins.generated.h" @ONLY)
file(GLOB_RECURSE sources CONFIGURE_DEPENDS src/WallpaperEngine/*.cpp)
list(FILTER sources EXCLUDE REGEX "/(Testing|WebBrowser|VideoPlayback)/|/Wayland[^/]*\\.cpp$|/C(Web|Video)\\.cpp$")
add_executable(izmaylovo-scene PerspectiveRenderer.cpp src/main.cpp src/External/MimeTypes/MimeTypes.cpp
    src/Steam/FileSystem/FileSystem.cpp ${sources})
target_compile_definitions(izmaylovo-scene PRIVATE ENABLE_X11 DEMOMODE=0 ERRORONLY=0)
target_compile_options(izmaylovo-scene PRIVATE -Wno-narrowing)
target_include_directories(izmaylovo-scene PRIVATE
    ${PROJECT_BINARY_DIR} ${PROJECT_SOURCE_DIR} src src/External/glslang-WallpaperEngine
    src/External/SPIRV-Cross-WallpaperEngine src/External/MimeTypes src/External/json/include
    src/External/stb src/External/kissfft ${LZ4_INCLUDE_DIR} ${FFMPEG_INCLUDE_DIR}
    ${PULSEAUDIO_INCLUDE_DIR} ${DBUS_INCLUDE_DIRS})
target_precompile_headers(izmaylovo-scene PRIVATE <algorithm> <memory> <string> <vector>
    <filesystem> <iostream> <nlohmann/json.hpp>)
target_link_libraries(izmaylovo-scene PRIVATE OpenGL::GL GLEW::GLEW ${LZ4_LIBRARY}
    SDL2::SDL2 ${FFMPEG_LIBRARIES} ${PULSEAUDIO_LIBRARY} Freetype::Freetype
    X11::X11 X11::Xrandr ${DBUS_LIBRARIES} kissfft glslang spirv-cross-core
    spirv-cross-glsl glfw argparse qjs)
install(TARGETS izmaylovo-scene RUNTIME DESTINATION bin)
install(FILES LICENSE DESTINATION share/licenses/izmaylovo-scene)
