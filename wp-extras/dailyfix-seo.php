<?php
/**
 * Plugin Name: DailyFix SEO Basics
 * Description: Adds a meta description and Open Graph / Twitter card tags (link previews for Threads, Pinterest, messengers). No external dependencies.
 * Version: 1.1
 *
 * Install as a must-use plugin: wp-content/mu-plugins/dailyfix-seo.php
 */

if (!defined('ABSPATH')) {
    exit;
}

function dailyfix_seo_clean($text) {
    $text = wp_strip_all_tags((string) $text);
    $text = html_entity_decode($text, ENT_QUOTES, 'UTF-8');
    return trim(preg_replace('/\s+/u', ' ', $text));
}

function dailyfix_seo_first_paragraph($html) {
    if (preg_match_all('/<p[^>]*>(.*?)<\/p>/is', (string) $html, $matches)) {
        foreach ($matches[1] as $candidate) {
            $clean = dailyfix_seo_clean($candidate);
            if (mb_strlen($clean) >= 60) {
                return $clean;
            }
        }
    }
    return '';
}

function dailyfix_seo_trim($text, $limit = 150) {
    if (mb_strlen($text) <= $limit) {
        return $text;
    }
    return mb_substr($text, 0, $limit - 1) . '…';
}

// Pinterest 도메인 인증(계정 단위 토큰이라 3개 사이트에 동일하게 쓴다) - 메인 페이지에만 출력
add_action('wp_head', function () {
    if (is_front_page() || is_home()) {
        echo '<meta name="p:domain_verify" content="20c04508325dc5ba241ed91a919b04dc">' . "\n";
    }
}, 1);

// AdSense 사이트 코드 - 모든 공개 페이지의 <head>에 넣는다(승인 전에는 광고가 나오지 않는다)
add_action('wp_head', function () {
    if (is_admin() || is_feed() || is_robots() || is_preview()) {
        return;
    }
    echo '<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-5672149391967711" crossorigin="anonymous"></script>' . "\n";
}, 2);

add_action('wp_head', function () {
    if (is_admin() || is_feed() || is_404()) {
        return;
    }

    $site_name = get_bloginfo('name');
    $title = wp_get_document_title();
    $description = '';
    $image = '';
    $url = home_url('/');
    $type = 'website';

    if (is_singular()) {
        $post = get_queried_object();
        if (!($post instanceof WP_Post)) {
            return;
        }
        $url = get_permalink($post);
        $type = is_singular('post') ? 'article' : 'website';
        if (has_excerpt($post)) {
            $description = dailyfix_seo_clean(get_the_excerpt($post));
        }
        if ($description === '') {
            $description = dailyfix_seo_first_paragraph($post->post_content);
        }
        $thumb = get_the_post_thumbnail_url($post, 'large');
        if ($thumb) {
            $image = $thumb;
        } elseif (preg_match('/<img[^>]+src=["\']([^"\']+)["\']/i', $post->post_content, $m)) {
            $image = $m[1];
        }
    }

    if ($description === '') {
        $description = dailyfix_seo_clean(get_bloginfo('description'));
    }
    $description = dailyfix_seo_trim($description);

    if ($description !== '') {
        echo '<meta name="description" content="' . esc_attr($description) . '">' . "\n";
    }
    echo '<meta property="og:locale" content="ko_KR">' . "\n";
    echo '<meta property="og:type" content="' . esc_attr($type) . '">' . "\n";
    echo '<meta property="og:site_name" content="' . esc_attr($site_name) . '">' . "\n";
    echo '<meta property="og:title" content="' . esc_attr($title) . '">' . "\n";
    echo '<meta property="og:url" content="' . esc_url($url) . '">' . "\n";
    if ($description !== '') {
        echo '<meta property="og:description" content="' . esc_attr($description) . '">' . "\n";
    }
    if ($image !== '') {
        echo '<meta property="og:image" content="' . esc_url($image) . '">' . "\n";
        echo '<meta name="twitter:card" content="summary_large_image">' . "\n";
    } else {
        echo '<meta name="twitter:card" content="summary">' . "\n";
    }
}, 5);

/* ------------------------------------------------------------------
 * 1.1 검색엔진이 보는 주소 정리와 구조화 데이터
 * ------------------------------------------------------------------ */

// 다른 안내소의 글로 합친 주소. 같은 안내소 안에서 합친 글은 워드프레스가 옛 주소를 스스로 넘겨준다.
function dailyfix_seo_moved() {
    return array(
        'tax.dailyfixpoint.com/%ea%b8%b0%ec%b4%88%ec%97%b0%ea%b8%88-%ec%8b%a0%ec%b2%ad-%ec%99%9c-%eb%82%98%eb%a7%8c-%ed%83%88%eb%9d%bd%ed%96%88%ec%9d%84%ea%b9%8c%ec%9a%94-%eb%b6%80%eb%aa%a8%eb%8b%98-%ec%9e%ac%ec%82%b0%c2%b7' => 'https://gov.dailyfixpoint.com/basic-pension-eligibility-terms-explained/',
        'life.dailyfixpoint.com/nongsikpum-voucher-online-vs-offline' => 'https://gov.dailyfixpoint.com/agri-food-voucher-checklist-guide/',
    );
}

add_action('template_redirect', function () {
    $host = isset($_SERVER['HTTP_HOST']) ? strtolower((string) $_SERVER['HTTP_HOST']) : '';
    $uri = isset($_SERVER['REQUEST_URI']) ? (string) $_SERVER['REQUEST_URI'] : '/';
    $path = strtolower(trim((string) strtok($uri, '?'), '/'));   // 한글 주소는 %ea 처럼 소문자로 맞춘다
    $moved = dailyfix_seo_moved();
    if ($path !== '' && isset($moved[$host . '/' . $path])) {
        wp_redirect($moved[$host . '/' . $path], 301, 'DailyFix');
        exit;
    }
    // 글쓴이가 하나뿐이라 글쓴이 목록은 첫 화면과 내용이 같다. 빈 '미분류' 목록도 첫 화면으로 보낸다.
    if (is_author() || is_category('uncategorized') || is_attachment()) {
        wp_safe_redirect(home_url('/'), 301);
        exit;
    }
}, 1);

// 사이트맵에서 글쓴이 목록을 뺀다
add_filter('wp_sitemaps_add_provider', function ($provider, $name) {
    return $name === 'users' ? false : $provider;
}, 10, 2);

// 날짜별·태그별 목록은 검색에 넣지 않는다(글 주소와 내용이 겹친다)
add_filter('wp_robots', function ($robots) {
    if (is_date() || is_tag()) {
        $robots['noindex'] = true;
        $robots['follow'] = true;
    }
    return $robots;
});

// 첫 화면과 분류 목록의 대표 주소(글과 고정 페이지는 워드프레스가 스스로 넣는다)
add_action('wp_head', function () {
    $url = '';
    if (is_front_page() || is_home()) {
        $url = home_url('/');
    } elseif (is_category()) {
        $link = get_category_link(get_queried_object_id());
        $url = is_string($link) ? $link : '';
    }
    if ($url === '' || (is_front_page() && is_page())) {
        return;
    }
    $paged = (int) get_query_var('paged');
    if ($paged > 1) {
        $url = trailingslashit($url) . 'page/' . $paged . '/';
    }
    echo '<link rel="canonical" href="' . esc_url($url) . '">' . "\n";
}, 4);

// 구조화 데이터(글 정보, 이동 경로, 사이트 이름)
add_action('wp_head', function () {
    $home = home_url('/');
    $publisher = array(
        '@type' => 'Organization',
        'name' => '데일리픽스',
        'url' => 'https://dailyfixpoint.com/',
    );
    $graph = array();

    if (is_front_page() || is_home()) {
        $graph[] = array(
            '@type' => 'WebSite',
            'name' => get_bloginfo('name'),
            'url' => $home,
            'inLanguage' => 'ko-KR',
            'publisher' => $publisher,
        );
    } elseif (is_singular('post')) {
        $post = get_queried_object();
        if (!($post instanceof WP_Post)) {
            return;
        }
        $url = get_permalink($post);
        $article = array(
            '@type' => 'Article',
            'headline' => dailyfix_seo_clean(get_the_title($post)),
            'mainEntityOfPage' => $url,
            'datePublished' => get_post_time('c', true, $post),
            'dateModified' => get_post_modified_time('c', true, $post),
            'inLanguage' => 'ko-KR',
            'author' => array(
                '@type' => 'Organization',
                'name' => '데일리픽스 편집팀',
                'url' => 'https://dailyfixpoint.com/about/',
            ),
            'publisher' => $publisher,
        );
        $thumb = get_the_post_thumbnail_url($post, 'large');
        if ($thumb) {
            $article['image'] = $thumb;
        }
        $graph[] = $article;

        $items = array(array('@type' => 'ListItem', 'position' => 1, 'name' => get_bloginfo('name'), 'item' => $home));
        $cats = get_the_category($post->ID);
        if (!empty($cats)) {
            $link = get_category_link($cats[0]->term_id);
            if (is_string($link)) {
                $items[] = array('@type' => 'ListItem', 'position' => 2, 'name' => $cats[0]->name, 'item' => $link);
            }
        }
        $items[] = array('@type' => 'ListItem', 'position' => count($items) + 1, 'name' => dailyfix_seo_clean(get_the_title($post)));
        $graph[] = array('@type' => 'BreadcrumbList', 'itemListElement' => $items);
    }

    if (!empty($graph)) {
        echo '<script type="application/ld+json">'
            . wp_json_encode(array('@context' => 'https://schema.org', '@graph' => $graph), JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP)
            . '</script>' . "\n";
    }
}, 6);
