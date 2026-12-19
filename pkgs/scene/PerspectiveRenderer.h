#pragma once
#include "WallpaperEngine/Render/CWallpaper.h"

namespace WallpaperEngine::Render {
std::unique_ptr<CWallpaper> makePerspectiveRenderer (
    const Wallpaper& wallpaper, RenderContext& context, AudioContext& audio,
    const WallpaperState::TextureUVsScaling& scaling, const uint32_t& clamp);
}
