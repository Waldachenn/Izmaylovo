#pragma once
#include "WallpaperEngine/Data/Model/Wallpaper.h"

namespace WallpaperEngine::Data::Model {
// A model project can use a perspective or an orthographic camera.
class Perspective final : public Wallpaper {
public:
    using Wallpaper::Wallpaper;
};
}
